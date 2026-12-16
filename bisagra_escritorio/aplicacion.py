"""Ventana principal y coordinación de las etapas del trabajo.

Ventana conserva el estado de la sesión y conecta los paneles construidos
por interfaz.py. Las tareas lentas pasan por Trabajador; sus resultados
vuelven al hilo de Qt mediante señales. Las medidas y decisiones se
guardan en los módulos de dominio, fuera de los controles de la ventana.
"""

import bisect
import os
import sys
import time
from pathlib import Path

import cv2
import numpy as np
from PySide6.QtCore import QStandardPaths, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QImage, QPixmap, QShortcut
from PySide6.QtMultimedia import QMediaPlayer
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from bisagra.entrada_salida import huella_archivo

from . import estabilizacion, motor, preferencias, previsualizacion, revision
from .controles import actualizar_transporte, propiedad_visual
from .interfaz import DeslizadorFotogramas, crear_leyenda_tiempo
from .linea_tiempo import LineaTiempo
from .progreso import Progreso

RAIZ = Path(__file__).resolve().parent.parent
DATOS_USUARIO = (
    Path(QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation) or str(Path.home()))
    / "bisagra"
)
TRABAJOS = (
    RAIZ / "results" / "desktop"
    if (RAIZ / "Abrir bisagra.vbs").exists()
    else DATOS_USUARIO / "trabajos"
)
PROYECTOS = (
    RAIZ / "proyectos" if (RAIZ / "Abrir bisagra.vbs").exists() else DATOS_USUARIO / "proyectos"
)
MOTIVOS = {
    "initial_reference": "Referencia inicial",
    "physical_reference_lost": "Pérdida de referencia",
    "same_reference_reacquired": "Referencia recuperada",
    "persistent_registration_change": "Cambio persistente: revisar",
    "geometry_changed": "Cambio de dimensiones",
    "physical_consensus": "Consenso físico",
    "no_physical_reference": "Sin referencia fiable",
    "physical_references_disagree": "Referencias en desacuerdo",
    "physical_landmark_consensus": "Consenso de esquinas físicas",
    "physical_region_consensus": "Consenso de regiones físicas",
    "physical_geometry_disagrees": "Geometría física incompatible",
}


class Trabajador(QThread):
    """Ejecuta una función lenta y comunica progreso, resultado o error al hilo de Qt."""

    progreso = Signal(float, str)
    terminada = Signal(object)
    fallida = Signal(str)
    fotograma = Signal(object)
    conteo = Signal(int, int)

    def __init__(self, fn):
        super().__init__()
        self.funcion = fn
        self.cancelacion = estabilizacion.Control()
        self.cancelacion.al_previsualizar = self.fotograma.emit
        self.cancelacion.al_contar_fotogramas = self.conteo.emit

    def run(self):
        try:
            self.terminada.emit(self.funcion(self.progreso.emit, self.cancelacion))
        except Exception as e:
            self.fallida.emit(str(e))


class Ventana(QMainWindow):
    """Coordina la sesión, los paneles y las tareas asíncronas de cada etapa."""

    def __init__(self):
        super().__init__()
        self.setWindowTitle("bisagra · Estabilización y revisión")
        self.resize(1400, 920)
        self.preparacion_imagen = None
        self._zonas_busqueda_guardadas = None
        self.propuesta = None
        self.resultado = None
        self.trabajador = None
        self.equipo = None
        self.imagen_previsualizacion = None
        self.secuencia = None
        self._revision_referencias = 0
        self._fuente_actual = None
        self._preparando = True
        self._seguir_avance = True
        self.trabajo_activo = None
        self._cache_estabilizacion = {}
        self._consulta = None
        self._lector_fotogramas = None
        self._analizando = False
        self._despues_pausa = None
        self.ordinal_elegido = None
        self._tramo_personalizado = False
        self._conteo_procesados = 0
        self._conteo_total = 0
        self.reproductor = QMediaPlayer(self)
        self.reproductor.setLoops(QMediaPlayer.Infinite)
        cuerpo = QWidget()
        self.setCentralWidget(cuerpo)
        disposicion = QVBoxLayout(cuerpo)
        titulo = QLabel("BISAGRA   /   Registro físico de película")
        titulo.setStyleSheet("font-size:22px;font-weight:600;padding:12px")
        disposicion.addWidget(titulo)
        self.recursos = QLabel("Comprobando CPU, GPU y codificador…")
        disposicion.addWidget(self.recursos)
        divisor = QSplitter()
        disposicion.addWidget(divisor, 1)
        izquierda = QWidget()
        formulario = QVBoxLayout(izquierda)
        desplazamiento = QScrollArea()
        desplazamiento.setWidgetResizable(True)
        desplazamiento.setWidget(izquierda)
        desplazamiento.setMinimumWidth(360)
        desplazamiento.setMaximumWidth(420)
        divisor.addWidget(desplazamiento)
        divisor.setChildrenCollapsible(False)
        self.fuente = QLineEdit()
        self.fuente.setPlaceholderText("Carpeta de originales")
        formulario.addWidget(self.fuente)
        self.elegir = QPushButton("Seleccionar originales…")
        self.elegir.clicked.connect(self.elegir_fuente)
        formulario.addWidget(self.elegir)
        self.cargar_secuencia = QPushButton("Cargar / actualizar secuencia")
        self.cargar_secuencia.clicked.connect(self.cargar_inventario)
        formulario.addWidget(self.cargar_secuencia)
        self.etiqueta_inventario = QLabel("Carga una carpeta para contar todos los originales.")
        self.etiqueta_inventario.setWordWrap(True)
        formulario.addWidget(self.etiqueta_inventario)
        self.formato = QComboBox()
        [
            self.formato.addItem(etiqueta, valor)
            for etiqueta, valor in [
                ("Super 8", "super8"),
                ("8 mm", "8mm"),
                ("9,5 mm", "9.5mm"),
                ("16 mm", "16mm"),
                ("35 mm", "35mm"),
                ("Personalizado", "custom"),
            ]
        ]
        formulario.addWidget(self.formato)
        self.start = QSpinBox(self)
        self.start.setRange(0, 10000000)
        self.start.hide()
        self.cantidad = QSpinBox(self)
        self.cantidad.setRange(1, 10000000)
        self.cantidad.setValue(240)
        self.cantidad.hide()
        self.secuencia_completa = QCheckBox(self)
        self.secuencia_completa.setChecked(True)
        self.secuencia_completa.hide()
        formulario.addWidget(QLabel("Fotograma limpio de referencia (índice desde 0)"))
        self.indice_referencia = QSpinBox()
        self.indice_referencia.setRange(0, 0)
        formulario.addWidget(self.indice_referencia)
        self.deslizador_referencia = DeslizadorFotogramas(Qt.Horizontal)
        self.deslizador_referencia.setRange(0, 0)
        formulario.addWidget(self.deslizador_referencia)
        self.deslizador_referencia.valueChanged.connect(self.indice_referencia.setValue)
        self.indice_referencia.valueChanged.connect(self.deslizador_referencia.setValue)
        self.archivo_referencia = QPushButton("Elegir un original limpio…")
        self.archivo_referencia.clicked.connect(self.elegir_referencia)
        formulario.addWidget(self.archivo_referencia)
        self.etiqueta_referencia = QLabel(
            "Elige un fotograma con al menos dos esquinas visibles por perforación."
        )
        self.etiqueta_referencia.setWordWrap(True)
        formulario.addWidget(self.etiqueta_referencia)
        self.detectar_referencias = QPushButton("Detectar referencias automáticamente")
        self.detectar_referencias.clicked.connect(self.detectar)
        formulario.addWidget(self.detectar_referencias)
        self.detectar_en_recuadros = QPushButton("Detectar dentro de los recuadros")
        self.detectar_en_recuadros.setToolTip(
            "Dibuja zonas con margen que contengan solo soporte físico. Busca perforaciones completas o parciales en cualquier posición dentro de esas zonas."
        )
        self.detectar_en_recuadros.clicked.connect(self.detectar_en_zonas)
        formulario.addWidget(self.detectar_en_recuadros)
        self.comparar_referencia_vecina = QCheckBox("Comparar referencias vecinas")
        self.comparar_referencia_vecina.setToolTip(
            "Compara como máximo tres originales. Se conserva el elegido si empatan; si cambia, se muestra el nuevo índice y se guarda la procedencia."
        )
        formulario.addWidget(self.comparar_referencia_vecina)
        pista = QLabel(
            "Se buscan perforaciones repetibles en varios fotogramas. Revisa que los recuadros estén sobre el soporte, no sobre la escena."
        )
        pista.setWordWrap(True)
        formulario.addWidget(pista)
        self.referencias = QTableWidget(0, 3)
        self.referencias.setHorizontalHeaderLabels(["Usar", "Referencia", "Cobertura"])
        self.referencias.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.referencias.setMaximumHeight(190)
        formulario.addWidget(self.referencias)
        formulario.addWidget(QLabel("ESTABILIZACIÓN"))
        self.salida = QLineEdit(str(TRABAJOS))
        formulario.addWidget(self.salida)
        self.elegir_salida = QPushButton("Carpeta de resultados…")
        self.elegir_salida.clicked.connect(self.elegir_destino)
        formulario.addWidget(self.elegir_salida)
        self.tareas_simultaneas = QSpinBox()
        self.tareas_simultaneas.setRange(1, min(32, os.cpu_count() or 1))
        self.tareas_simultaneas.setValue(min(8, os.cpu_count() or 1))
        self.fps = QSpinBox()
        self.fps.setRange(1, 60)
        self.fps.setValue(18)
        self.cadencias = QComboBox()
        self.cadencias.addItems(
            [
                "16 fps (8 mm, 9,5 mm)",
                "18 fps (Super 8)",
                "24 fps (16 mm, 35 mm, Super 8 sonoro)",
                "25 fps (vídeo PAL)",
                "30 fps (vídeo NTSC)",
                "Otra cadencia…",
            ]
        )
        self.cadencias.setCurrentIndex(1)
        self.cadencias.activated.connect(self.elegir_cadencia)
        self.fps.valueChanged.connect(
            lambda v: self.cadencias.setCurrentIndex(
                [16, 18, 24, 25, 30].index(v) if v in [16, 18, 24, 25, 30] else 5
            )
        )
        self.formato.setToolTip("Formato de la película.")
        self.fps.setToolTip(
            "Velocidad de la vista y de la previsualización. No modifica la estabilización ni sus índices de originales."
        )
        for label, control in [
            ("Tareas simultáneas", self.tareas_simultaneas),
            ("Cadencia (fps)", self.fps),
        ]:
            formulario.addWidget(QLabel(label))
            formulario.addWidget(control)
        formulario.addWidget(self.cadencias)
        self.boton_analizar = QPushButton("Empezar estabilización")
        self.boton_analizar.setObjectName("primario")
        self.boton_analizar.clicked.connect(self.analizar)
        formulario.addWidget(self.boton_analizar)
        self.limpiar = QPushButton("Limpiar estabilización actual")
        self.limpiar.clicked.connect(self.limpiar_estabilizacion)
        self.limpiar.setToolTip(
            "Retira la estabilización del proyecto para empezar otro. Conserva las referencias y los archivos del análisis anterior."
        )
        formulario.addWidget(self.limpiar)
        self.cancelacion = QPushButton("Detener")
        self.cancelacion.clicked.connect(self.detener_trabajo)
        self.cancelacion.setEnabled(False)
        formulario.addWidget(self.cancelacion)
        self.abrir = QPushButton("Abrir prueba guardada…")
        self.abrir.clicked.connect(self.abrir_resultado)
        formulario.addWidget(self.abrir)
        formulario.addStretch()
        self.boton_exportar = QPushButton("Rotación, recorte y exportación…")
        self.boton_exportar.clicked.connect(self.ir_exportar_video)
        formulario.insertWidget(formulario.count() - 1, self.boton_exportar)
        self.exportar_analisis = QPushButton("Exportar un análisis terminado…")
        self.exportar_analisis.clicked.connect(self.abrir_analisis_para_video)
        formulario.insertWidget(formulario.count() - 1, self.exportar_analisis)
        self.observar = QPushButton("Abrir análisis en curso o interrumpido…")
        self.observar.clicked.connect(self.abrir_parcial)
        formulario.insertWidget(formulario.count() - 1, self.observar)
        derecha = QWidget()
        vistas = QVBoxLayout(derecha)
        divisor.addWidget(derecha)
        divisor.setStretchFactor(1, 1)
        self.visor = QStackedWidget()
        self.imagen = QLabel("Selecciona los originales y pulsa «Detectar referencias».")
        self.imagen.setAlignment(Qt.AlignCenter)
        self.imagen.setMinimumSize(400, 220)
        self.imagen.setWordWrap(True)
        self.video = QVideoWidget()
        self.reproductor.setVideoOutput(self.video)
        self.visor.addWidget(self.imagen)
        self.visor.addWidget(self.video)
        vistas.addWidget(self.visor, 1)
        controles = QHBoxLayout()
        self.reproducir = QPushButton()
        actualizar_transporte(self.reproducir, False)
        self.reproducir.clicked.connect(self.alternar_reproduccion)
        controles.addWidget(self.reproducir)
        self.previous = QPushButton("◀ Fotograma")
        self.previous.clicked.connect(lambda: self.avanzar_fotogramas(-1))
        self.previous.setToolTip("Pausar y mostrar el fotograma anterior")
        controles.addWidget(self.previous)
        self.next = QPushButton("Fotograma ▶")
        self.next.clicked.connect(lambda: self.avanzar_fotogramas(1))
        self.next.setToolTip("Pausar y mostrar el fotograma siguiente")
        controles.addWidget(self.next)
        self.problema = QPushButton("Siguiente problema")
        self.problema.clicked.connect(self.siguiente_problema)
        controles.addWidget(self.problema)
        self.revisar_aqui = QPushButton("Validar / resolver este cuadro…")
        self.revisar_aqui.clicked.connect(lambda: self.revisar_fotograma())
        controles.addWidget(self.revisar_aqui)
        vistas.addLayout(controles)
        self.deslizador = DeslizadorFotogramas(Qt.Horizontal)
        self.deslizador.sliderMoved.connect(self.buscar_fotograma)
        vistas.addWidget(self.deslizador)
        self.deslizador.hide()
        self._intencion_busqueda = None
        self.deslizador.sliderPressed.connect(self.iniciar_busqueda)
        self.deslizador.sliderReleased.connect(self.terminar_busqueda)
        self.linea_tiempo = LineaTiempo()
        self.linea_tiempo.fotograma_elegido.connect(self.buscar_ordinal)
        self.linea_tiempo.busqueda_iniciada.connect(self.iniciar_busqueda)
        self.linea_tiempo.busqueda_terminada.connect(self.terminar_busqueda)
        self.linea_tiempo.tramo_cambiado.connect(self.elegir_tramo)
        vistas.addWidget(self.linea_tiempo)
        leyenda = crear_leyenda_tiempo()
        vistas.addWidget(leyenda)
        self.etiqueta_fotograma = QLabel(self)
        self.etiqueta_fotograma.setWordWrap(True)
        vistas.addWidget(self.etiqueta_fotograma)
        self.segmentos = QTableWidget(0, 3, self)
        self.segmentos.setHorizontalHeaderLabels(
            ["Intervalo", "Estado / motivo", "Revisión pendiente"]
        )
        self.segmentos.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.segmentos.hide()
        note = QLabel(
            "Previsualización monocroma de análisis. Los originales conservan su profundidad y formato. Los fotogramas rechazados se muestran sin corregir."
        )
        note.setWordWrap(True)
        vistas.addWidget(note)
        note.hide()
        self.imagen.setToolTip(note.text())
        self.estado = QLabel("Preparando aplicación…")
        self.estado.setWordWrap(True)
        disposicion.addWidget(self.estado)
        self.progreso = Progreso()
        disposicion.addWidget(self.progreso)
        acciones = QHBoxLayout()
        disposicion.addLayout(acciones)
        self.boton_pausa = QPushButton("Pausar y guardar")
        self.boton_pausa.clicked.connect(self.pausar_trabajo)
        self.boton_reanudar = QPushButton("Continuar estabilización")
        self.boton_reanudar.clicked.connect(self.reanudar_trabajo)
        self.boton_exportar_avance = QPushButton("Exportar avance…")
        self.boton_exportar_avance.clicked.connect(self.exportar_avance)
        self.boton_revisar = QPushButton("Revisar pendientes…")
        self.boton_revisar.clicked.connect(lambda: self.revisar_fotograma(pending_first=True))
        self.comparacion_adicional = QPushButton("Preparar vídeo de previsualización…")
        self.comparacion_adicional.clicked.connect(self.preparar_comparacion)
        self.comparacion_adicional.setToolTip(
            "Genera un vídeo comparativo fluido con la estabilización y las revisiones actuales, sin volver a analizar los originales."
        )
        self.boton_adaptable = QPushButton("Probar estabilización adaptable…")
        self.boton_adaptable.clicked.connect(self.probar_adaptable)
        self.boton_adaptable.setToolTip(
            "Experimental: compara el giro con referencias completas o parciales y guarda otro proyecto."
        )
        formulario.insertWidget(formulario.count() - 1, self.boton_adaptable)
        for boton in [
            self.boton_pausa,
            self.boton_reanudar,
            self.boton_exportar_avance,
            self.boton_revisar,
            self.comparacion_adicional,
        ]:
            acciones.addWidget(boton)
        self.reproductor.errorOccurred.connect(
            lambda err, msg: self.estado.setText("No se pudo reproducir el vídeo: " + msg)
        )
        self.reproductor.positionChanged.connect(self.actualizar_posicion)
        self.fuente.textChanged.connect(self.cambiar_fuente)
        self.formato.currentTextChanged.connect(self.cambiar_formato)
        self.indice_referencia.valueChanged.connect(self.cambiar_referencia)
        self._reloj_fotogramas = QTimer(self)
        self._reloj_fotogramas.timeout.connect(self.avanzar_previsualizacion)
        self._lector_fuente = None
        self._solicitud_fuente = None
        self._solicitud_fuente_iniciada = None
        self._revision_fuente = 0
        self._reloj_fuente = QTimer(self)
        self._reloj_fuente.setSingleShot(True)
        self._reloj_fuente.setInterval(60)
        self._reloj_fuente.timeout.connect(self.leer_fotograma_fuente)
        self.reproductor.playbackStateChanged.connect(self.actualizar_reproduccion)
        self._ruta_proyecto = None
        self._paneles = []
        self._cargando_proyecto = False
        self._analisis_no_recuperado = None
        self.inicio = self.takeCentralWidget()
        self.espacio_trabajo = QStackedWidget()
        self.espacio_trabajo.addWidget(self.inicio)
        self.setCentralWidget(self.espacio_trabajo)
        from .interfaz import organizar

        organizar(
            self,
            formulario,
            desplazamiento,
            divisor,
            derecha,
            vistas,
            titulo,
            pista,
            controles,
            acciones,
            leyenda,
        )
        self.atajos_fotogramas = []
        for tecla, paso in [("Left", -1), ("Right", 1)]:
            atajo = QShortcut(tecla, self.visores_etapa.widget(1))
            atajo.setContext(Qt.WidgetWithChildrenShortcut)
            atajo.activated.connect(lambda d=paso: self.avanzar_fotogramas(d))
            self.atajos_fotogramas.append(atajo)
        self.marcar_ocupado(False)
        self.reloj_observacion = QTimer(self)
        self.reloj_observacion.setInterval(1500)
        self.reloj_observacion.timeout.connect(self.consultar_progreso)
        self.iniciar_tarea(lambda p, c: motor.detectar_equipo(), self.recursos_listos)

    def cambiar_formato(self, *args):
        self.invalidar()
        cadencias = {"super8": 18, "8mm": 16, "9.5mm": 16, "16mm": 24, "35mm": 24}
        valor = cadencias.get(self.formato.currentData())
        if valor is not None:
            self.fps.setValue(valor)

    def elegir_cadencia(self, indice):
        if indice < 5:
            self.fps.setValue([16, 18, 24, 25, 30][indice])
        else:
            self.fps.setFocus()
            self.fps.selectAll()

    def actualizar_reproduccion(self, *args):
        actualizar_transporte(self.reproducir, self.reproduccion_activa())

    def reproduccion_activa(self):
        return bool(getattr(self, "_intencion_busqueda", False)) or (
            self._reloj_fotogramas.isActive()
            or self.reproductor.playbackState() == QMediaPlayer.PlayingState
        )

    def iniciar_busqueda(self):
        self._intencion_busqueda = self.reproduccion_activa()
        self._reloj_fotogramas.stop()
        self.reproductor.pause()

    def terminar_busqueda(self):
        continuar = self._intencion_busqueda
        self._intencion_busqueda = None
        if continuar:
            if self.visor.currentIndex() == 1:
                self.reproductor.play()
            elif self.ordinales_reproduccion():
                self._reloj_fotogramas.start(max(1, round(1000 / self.fps.value())))
        self.actualizar_reproduccion()

    def pausar_reproduccion(self):
        self._intencion_busqueda = None
        self._reloj_fotogramas.stop()
        self.reproductor.pause()
        self.actualizar_reproduccion()

    def keyPressEvent(self, event):
        if (
            self.espacio_trabajo.currentWidget() is self.inicio
            and self.visores_etapa.currentIndex() == 1
            and event.key() in (Qt.Key_Left, Qt.Key_Right)
        ):
            self.avanzar_fotogramas(-1 if event.key() == Qt.Key_Left else 1)
            event.accept()
            return
        super().keyPressEvent(event)

    def limpiar_estabilizacion(self):
        if self.trabajador and self.trabajador.isRunning():
            return
        if not self.salir_panel():
            return
        pagina = self.espacio_trabajo.currentWidget()
        etapa = next(
            (clave for clave, boton in self.botones_vista.items() if boton.isChecked()),
            "estabilizacion",
        )
        self.reloj_observacion.stop()
        self.pausar_reproduccion()
        self.reproductor.setSource(QUrl())
        self.trabajo_activo = None
        self._analisis_no_recuperado = None
        self.resultado = None
        self.ordinal_elegido = None
        self.imagen_previsualizacion = None
        self._cache_estabilizacion = {}
        self._indice_filas = {}
        self._preparando = True
        self.segmentos.setRowCount(0)
        self.linea_tiempo.establecer_filas(0, 1, [])
        self.deslizador.setRange(0, 0)
        self.imagen.clear()
        self.visor.setCurrentIndex(0)
        self.etiqueta_fotograma.setText("Estabilización vacía.")
        self.progreso.reiniciar()
        if self.secuencia:
            self.preparar_intervalo(len(self.secuencia["files"]))
        elif self.propuesta:
            self.preparar_intervalo(len(self.propuesta["files"]))
        self.etiqueta_inventario.setText(
            f"{len(self.secuencia['files']):,} originales cargados."
            if self.secuencia
            else "Carga / actualiza la secuencia para preparar otra estabilización."
        )
        self.marcar_ocupado(False)
        if pagina is self.inicio:
            if self.visores_etapa.currentIndex() == 1:
                self.mostrar_preparacion()
        else:
            vacia = QWidget()
            vacia.etapa = etapa
            vacia.setObjectName("sin_estabilizacion")
            columna = QVBoxLayout(vacia)
            texto = QLabel("No hay una estabilización abierta.")
            texto.setAlignment(Qt.AlignCenter)
            columna.addWidget(texto)
            self.integrar_panel(vacia)
        self.marcar_vista()
        if self._ruta_proyecto:
            self.guardar_proyecto()
        self.estado.setText(
            "Estabilización retirada del proyecto. Los archivos anteriores siguen guardados. "
            + (
                "Revisa las referencias e inicia una estabilización nueva."
                if self.propuesta
                else "Carga la secuencia y detecta las referencias para iniciar otra estabilización."
            )
        )

    def marcar_vista(self):
        from .interfaz import marcar_vista

        marcar_vista(self)

    def ir_fuente(self):
        if not self.salir_panel():
            return
        self.pausar_reproduccion()
        self.espacio_trabajo.setCurrentWidget(self.inicio)
        self.visores_etapa.setCurrentIndex(0)
        self.opciones_etapa.setCurrentIndex(0)
        self.marcar_vista()
        if self.puede_mostrar_referencias_guardadas():
            self.cargar_referencias_guardadas()
        elif self.secuencia and self.imagen_referencia is None:
            self.solicitar_fotograma_fuente()

    def puede_mostrar_referencias_guardadas(self):
        """Comprueba que la sesión aún pueda recuperar las referencias de su análisis."""
        return bool(
            self.propuesta is None
            and self.imagen_referencia is None
            and self.secuencia is None
            and self.trabajo_activo
            and self.resultado
            and Path(self.fuente.text()).resolve()
            == Path(self.resultado["spec"]["source_root"]).resolve()
        )

    def cargar_referencias_guardadas(self):
        """Carga y dibuja la calibración guardada sin iniciar otro análisis.

        Comprueba la identidad del original y la revisión de la solicitud antes
        de mostrar el resultado. Un cambio de fuente descarta la lectura anterior.
        """
        if not self.puede_mostrar_referencias_guardadas():
            return
        if (
            getattr(self, "_trabajador_referencias", None)
            and self._trabajador_referencias.isRunning()
        ):
            return
        trabajo = self.trabajo_activo
        version = self._revision_referencias

        def leer(p, c):
            from bisagra.proceso import cargar_calibracion

            calibracion, _, imagen, _ = cargar_calibracion(Path(trabajo) / "calibration")
            ruta = Path(calibracion["reference_file"])
            entrada = {
                "name": ruta.name,
                "size": ruta.stat().st_size,
                "mtime_ns": ruta.stat().st_mtime_ns,
            }
            if huella_archivo(ruta) != calibracion["reference_sha256"]:
                raise ValueError("Cambió el original de referencia del análisis.")
            pic, _ = previsualizacion.vista_original(
                str(ruta.parent), entrada, imagen.shape[1], motor.leer_verificado
            )
            dibujo = cv2.cvtColor(pic, cv2.COLOR_BGR2RGB)
            for indice, referencia in enumerate(calibracion["anchors"]):
                x, y, ancho, alto = referencia["box"]
                cv2.rectangle(dibujo, (x, y), (x + ancho, y + alto), (110, 240, 190), 3)
                cv2.putText(
                    dibujo,
                    str(indice + 1),
                    (x + 4, y + 20),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.7,
                    (255, 190, 80),
                    2,
                )
            return trabajo, dibujo, calibracion

        def mostrar(resultado):
            origen, imagen, calibracion = resultado
            if (
                origen != self.trabajo_activo
                or version != self._revision_referencias
                or not self.puede_mostrar_referencias_guardadas()
            ):
                return
            self.imagen_referencia = QImage(
                imagen.data,
                imagen.shape[1],
                imagen.shape[0],
                imagen.strides[0],
                QImage.Format_RGB888,
            ).copy()
            self.visor_fuente.mostrar(self.imagen_referencia)
            self.referencias.setRowCount(len(calibracion["anchors"]))
            for i, referencia in enumerate(calibracion["anchors"]):
                for j, valor in enumerate(["Sí", str(i + 1), "Guardada en el análisis"]):
                    self.referencias.setItem(i, j, QTableWidgetItem(valor))
            self.estado.setText(
                "Referencias del análisis guardado. Para recalibrar, carga la secuencia y detecta nuevas referencias; las medidas guardadas conservan su calibración."
            )

        self._trabajador_referencias = Trabajador(leer)
        self._trabajador_referencias.terminada.connect(mostrar)
        self._trabajador_referencias.fallida.connect(lambda mensaje: self.estado.setText(mensaje))
        self._trabajador_referencias.start()

    def ir_estabilizacion(self):
        if not self.salir_panel():
            return
        self.espacio_trabajo.setCurrentWidget(self.inicio)
        self.visores_etapa.setCurrentIndex(1)
        self.opciones_etapa.setCurrentIndex(1)
        self.marcar_vista()
        if self._preparando or not (self.resultado and self.resultado["rows"]):
            self.mostrar_preparacion()
        elif (
            self.resultado
            and self.resultado["rows"]
            and not self._analizando
            and self.imagen_previsualizacion is None
        ):
            self.seleccionar_ordinal(self.resultado["rows"][0]["ordinal"])

    def preparar_intervalo(self, total):
        self.linea_tiempo.setEnabled(total > 0)
        self.linea_tiempo.establecer_filas(0, total, [])
        self.linea_tiempo.establecer_tramo(0, total - 1, True)
        self.elegir_tramo(0, total - 1)
        self._tramo_personalizado = False

    def elegir_tramo(self, inicio, fin):
        self.pausar_reproduccion()
        self._tramo_personalizado = True
        self.start.setValue(inicio)
        self.cantidad.setValue(fin - inicio + 1)
        self.secuencia_completa.setChecked(inicio == 0 and fin == self.linea_tiempo.cantidad - 1)
        self.deslizador.setRange(
            0,
            (
                len(self.resultado["rows"]) - 1
                if not self._preparando and self.resultado and self.resultado["rows"]
                else self.linea_tiempo.cantidad - 1
            ),
        )
        self.refrescar_conteo()
        self.reproducir.setEnabled(
            bool(self.ordinales_reproduccion())
            and not (self.trabajador and self.trabajador.isRunning())
        )

    def refrescar_conteo(self):
        if self._analizando:
            procesados, total = self._conteo_procesados, self._conteo_total
        else:
            total = (
                self.cantidad.value() if self.propuesta or self.secuencia or self.resultado else 0
            )
            inicio = self.start.value()
            fin = inicio + total
            procesados = (
                sum(inicio <= r["ordinal"] < fin for r in self.resultado["rows"])
                if self.resultado and not self._preparando
                else 0
            )
        completo = bool((self.resultado or {}).get("complete")) and not self._preparando
        ocupado = getattr(self, "_ocupado_ui", False)
        pendientes = sum(
            revision.necesita_revision(r) for r in (self.resultado or {}).get("rows", [])
        )
        estado = (
            "Estabilizando"
            if self._analizando
            else (
                "Estabilización terminada"
                if completo
                else (
                    "Estabilización pausada"
                    if (self.resultado or {}).get("paused")
                    else "Listo para estabilizar"
                )
            )
        )
        if ocupado and not self._analizando:
            estado = "Preparando"
        elif not completo and not self.propuesta:
            estado = (
                "Define las referencias en Fuente"
                if self.secuencia
                else "Carga una secuencia en Fuente"
            )
        self.avance_fotogramas.setText(
            f"{estado} · {procesados:,} de {total:,} fotogramas"
            + (f" · {pendientes} pendientes" if pendientes else "")
        )
        propiedad_visual(
            self.avance_fotogramas,
            "tono",
            "neutro" if ocupado else "aviso" if pendientes else "listo" if completo else "neutro",
        )
        self.progreso.setVisible(not completo or ocupado)
        self.espacio_barra.setVisible(completo and not ocupado)
        self.boton_analizar.setText(
            "Volver a estabilizar" if completo else "Empezar estabilización"
        )
        propiedad_visual(self.boton_analizar, "secundario", completo)
        propiedad_visual(self.problema, "principal", completo and pendientes > 0)
        propiedad_visual(self.boton_exportar_avance, "principal", completo and not pendientes)
        self.problema.setText(
            f"Siguiente pendiente ({pendientes})" if pendientes else "Sin pendientes"
        )
        self.problema.setEnabled(bool(pendientes))

    def actualizar_conteo(self, procesados, total):
        self._conteo_total = total
        self._conteo_procesados = min(total, max(self._conteo_procesados, procesados))
        self.refrescar_conteo()

    def ordinales_reproduccion(self):
        """Obtiene los ordinales que puede reproducir el visor respetando las exclusiones."""
        inicio = self.start.value()
        fin = inicio + self.cantidad.value()
        if self._preparando and self.secuencia:
            return range(max(0, inicio), min(fin, len(self.secuencia["files"])))
        if not self.resultado:
            return ()
        filas = self.resultado["rows"]
        clave = (id(filas), len(filas), inicio, fin)
        if getattr(self, "_clave_reproduccion", None) != clave:
            self._clave_reproduccion = clave
            self._ordinales_reproduccion = tuple(
                r["ordinal"]
                for r in filas
                if inicio <= r["ordinal"] < fin
                and r.get("review_decision", {}).get("action") != "exclude"
            )
        return self._ordinales_reproduccion

    def mostrar_preparacion(self):
        if self.imagen_referencia is not None:
            self.imagen_previsualizacion = self.imagen_referencia
            self.visor.setCurrentIndex(0)
            self.ajustar_previsualizacion()
            self.etiqueta_fotograma.setText(
                self.etiqueta_referencia.text() + " · Original, listo para estabilizar."
            )
            self.etiqueta_fotograma.setStyleSheet("")
        else:
            self.imagen.setText(
                "Cargando el fotograma de referencia…"
                if self.secuencia
                else "Carga una secuencia en Fuente para preparar la estabilización."
            )

    def mostrar_avance_visual(self, evento):
        if (
            not self._analizando
            or not self._seguir_avance
            or str(evento["job"]) != str(self.trabajo_activo)
        ):
            return
        if (
            self.espacio_trabajo.currentWidget() is not self.inicio
            or self.visores_etapa.currentIndex() != 1
        ):
            return
        fila = evento["row"]
        pic = evento["image"]
        rgb = cv2.cvtColor(pic, cv2.COLOR_BGR2RGB)
        self.imagen_previsualizacion = QImage(
            rgb.data, rgb.shape[1], rgb.shape[0], rgb.strides[0], QImage.Format_RGB888
        ).copy()
        self.ordinal_elegido = fila["ordinal"]
        self.linea_tiempo.establecer_actual(fila["ordinal"])
        self.mostrar_estado_fotograma(fila, "Estabilizando…")
        self.visor.setCurrentIndex(0)
        self.ajustar_previsualizacion()

    def region_visible(self, propuesta):
        if "display_roi" in propuesta:
            return propuesta["display_roi"]
        if "calibration" in propuesta:
            alto, ancho = self.propuesta["image"].shape
            x, y, w, h = propuesta["calibration"]["box"]
            return [x / ancho, y / alto, (x + w) / ancho, (y + h) / alto]
        return propuesta["anchor"]["roi"]

    def refrescar_regiones(self, seleccion=None):
        self.visor_fuente.establecer_regiones(
            [self.region_visible(p) for p in self.propuesta["proposals"]], seleccion
        )
        self.referencias.setRowCount(len(self.propuesta["proposals"]))
        for i, p in enumerate(self.propuesta["proposals"]):
            elemento = QTableWidgetItem()
            elemento.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
            elemento.setCheckState(Qt.Checked)
            self.referencias.setItem(i, 0, elemento)
        self.visor_fuente.editar(not bool(self.trabajador and self.trabajador.isRunning()))
        self.boton_analizar.setEnabled(
            not bool(self.trabajador and self.trabajador.isRunning()) and not self._analizando
        )
        self.boton_analizar.setToolTip("Iniciar la estabilización con las referencias elegidas")

    def ajustar_region(self, indice, region):
        if not self.propuesta:
            return
        propuesta = self.propuesta["proposals"][indice]
        visible = self.region_visible(propuesta)
        busqueda = propuesta["anchor"]["roi"]
        # Conservar el margen de búsqueda alrededor del recuadro visible.
        propuesta["anchor"]["roi"] = [
            max(0, min(1, nuevo + anterior - borde))
            for nuevo, anterior, borde in zip(region, busqueda, visible)
        ]
        propuesta["display_roi"] = list(region)
        propuesta["manual_pending"] = True
        self.estado.setText(
            "Referencia ajustada. Se comprobará en las muestras al iniciar la estabilización."
        )

    def agregar_region(self, region):
        if not self.propuesta:
            if not self.secuencia or self.imagen_referencia is None:
                return
            raiz = self.fuente.text()
            formato = self.formato.currentData()
            ref = self.indice_referencia.value()
            preparacion = dict(self.preparacion_imagen) if self.preparacion_imagen else None

            def preparada(propuesta):
                propuesta["whole"] = self.secuencia_completa.isChecked()
                self.propuesta = propuesta
                self._motivo_invalidacion = None
                self.agregar_region(region)

            self.iniciar_tarea(
                lambda p, c: motor.preparar_referencias_manuales(
                    raiz, formato, ref, preparacion, p, c
                ),
                preparada,
            )
            return
        import uuid

        self.propuesta["proposals"].append(
            {
                "anchor": {
                    "id": "manual_" + uuid.uuid4().hex[:12],
                    "kind": "perforation",
                    "roi": region,
                    "search_halo": True,
                },
                "coverage": 0,
                "manual_pending": True,
            }
        )
        self.refrescar_regiones(len(self.propuesta["proposals"]) - 1)
        self.estado.setText(
            "Referencia añadida. Se comprobará en las muestras al iniciar la estabilización."
        )

    def borrar_region(self, indice):
        if not self.propuesta:
            return
        del self.propuesta["proposals"][indice]
        self.refrescar_regiones(-1)
        self.estado.setText("Referencia eliminada.")

    def salir_panel(self):
        panel = self.espacio_trabajo.currentWidget()
        if panel is self.inicio:
            return True
        if getattr(panel, "cargando", False) or any(
            w and w.isRunning()
            for w in [
                getattr(panel, "trabajador", None),
                getattr(panel, "tarea", None),
                getattr(panel, "_lector_vista", None),
            ]
        ):
            self.statusBar().showMessage("Terminando la operación de esta vista…", 4000)
            return False
        if hasattr(panel, "descartar_cambios") and not panel.descartar_cambios():
            return False
        if hasattr(panel, "sin_guardar"):
            panel.sin_guardar = False
        if hasattr(panel, "detener_reproduccion"):
            panel.detener_reproduccion()
        if hasattr(panel, "reloj"):
            panel.reloj.stop()
        return True

    def mostrar_inicio(self):
        if self.salir_panel():
            self.espacio_trabajo.setCurrentWidget(self.inicio)
            self.marcar_vista()

    def integrar_panel(self, panel):
        self.pausar_reproduccion()
        panel.setWindowFlags(Qt.Widget)
        self.espacio_trabajo.addWidget(panel)
        self._paneles.append(panel)
        self.espacio_trabajo.setCurrentWidget(panel)
        self.marcar_vista()
        # Liberar las páginas inactivas tras terminar sus tareas para limitar la memoria.
        for old in list(self._paneles):
            if old is not panel:
                self.espacio_trabajo.removeWidget(old)
                old.deleteLater()
                self._paneles.remove(old)

    def configuracion(self):
        """Recoge una instantánea serializable de los controles de la sesión."""
        return {
            "source": self.fuente.text(),
            "format": self.formato.currentData(),
            "start": self.start.value(),
            "count": self.cantidad.value(),
            "whole": self.secuencia_completa.isChecked(),
            "reference": self.indice_referencia.value(),
            "workers": self.tareas_simultaneas.value(),
            "playback_fps": self.fps.value(),
            "video_preview": False,
            "output": self.salida.text(),
            "preparacion_imagen": self.preparacion_imagen,
            "comparar_referencia_vecina": self.comparar_referencia_vecina.isChecked(),
            "busqueda_fisica": self._zonas_busqueda_guardadas,
        }

    def guardar_proyecto(self):
        """Guarda la configuración actual y los ajustes pendientes del panel de exportación."""
        from . import proyecto

        ruta = self._ruta_proyecto
        if not ruta:
            ruta, _ = QFileDialog.getSaveFileName(
                self,
                "Guardar proyecto",
                str(PROYECTOS / "Sin título.bisagra"),
                "Proyecto bisagra (*.bisagra)",
            )
        if not ruta:
            return False
        try:
            if self._analisis_no_recuperado and not self.trabajo_activo:
                raise ValueError(
                    "No se pudo recuperar la estabilización de este proyecto. "
                    "No se sobrescribió el archivo. Recupera el análisis con Proyecto → "
                    "Abrir análisis sin proyecto…, o guárdalo con esta versión en el computador de origen."
                )
            panel = self.espacio_trabajo.currentWidget()
            if hasattr(panel, "values") and hasattr(panel, "trabajo"):
                from .exportacion import guardar_ajustes

                guardar_ajustes(panel.trabajo, panel.valores())
            self._ruta_proyecto = proyecto.guardar(ruta, self.configuracion(), self.trabajo_activo)
            preferencias.recordar_proyecto(self._ruta_proyecto)
            self.setWindowTitle("bisagra · " + Path(ruta).stem)
            self.statusBar().showMessage(
                "Proyecto guardado con la estabilización incorporada. Puedes trasladarlo junto con las fotos."
                if self.trabajo_activo
                else "Proyecto guardado sin estabilización: todavía no hay medidas incorporadas.",
                8000,
            )
            return True
        except Exception as e:
            self.mostrar_error(str(e))
            return False

    def guardar_proyecto_como(self):
        previous = self._ruta_proyecto
        self._ruta_proyecto = None
        self.guardar_proyecto()
        if not self._ruta_proyecto:
            self._ruta_proyecto = previous

    def nuevo_proyecto(self):
        """Cierra la sesión activa tras detener sus tareas y vacía sus vistas y vínculos."""
        if self.trabajador and self.trabajador.isRunning():
            self.statusBar().showMessage(
                "Pausa la estabilización antes de cambiar de proyecto.", 5000
            )
            return
        if not self.salir_panel():
            return
        self.espacio_trabajo.setCurrentWidget(self.inicio)
        self.reloj_observacion.stop()
        self._reloj_fotogramas.stop()
        self.reproductor.stop()
        self.reproductor.setSource(QUrl())
        self.preparacion_imagen = None
        self._zonas_busqueda_guardadas = None
        self.comparar_referencia_vecina.setChecked(False)
        self._ruta_proyecto = None
        self.trabajo_activo = None
        self._analisis_no_recuperado = None
        self.resultado = None
        self.secuencia = None
        self.ordinal_elegido = None
        self.imagen_previsualizacion = None
        self.fuente.clear()
        self.segmentos.setRowCount(0)
        self.linea_tiempo.establecer_filas(0, 1, [])
        self.imagen.clear()
        self.marcar_ocupado(False)
        self.setWindowTitle("bisagra · Sin título")
        self.visor_fuente.vaciar()
        self.ir_fuente()

    def actualizar_recientes(self):
        self.menu_recientes.clear()
        rutas = preferencias.lista("proyectos_recientes")
        if not rutas:
            self.menu_recientes.addAction("No hay proyectos recientes").setEnabled(False)
        for ruta in rutas:
            accion = self.menu_recientes.addAction(
                Path(ruta).stem, lambda marcado=False, p=ruta: self.abrir_proyecto(p)
            )
            accion.setToolTip(ruta)
            accion.setStatusTip(ruta)
            accion.setEnabled(Path(ruta).is_file())
        if rutas:
            self.menu_recientes.addSeparator()
            self.menu_recientes.addAction(
                "Vaciar lista", lambda: preferencias.ajustes().remove("proyectos_recientes")
            )

    def abrir_almacenamiento(self):
        lectores = [
            self.trabajador,
            self._lector_fuente,
            self._lector_fotogramas,
            self._consulta,
            getattr(self, "_trabajador_referencias", None),
        ]
        if any(t and t.isRunning() for t in lectores):
            self.statusBar().showMessage(
                "Pausa el análisis y espera a que termine la operación antes de gestionar el almacenamiento.",
                6000,
            )
            return
        if not self.salir_panel():
            return
        self.reloj_observacion.stop()
        self._reloj_fuente.stop()
        self._reloj_fotogramas.stop()
        self.reproductor.stop()
        self.reproductor.setSource(QUrl())
        # Libera los videos y las vistas que podrían pertenecer a la caché.
        self.espacio_trabajo.setCurrentWidget(self.inicio)
        for panel in list(self._paneles):
            if hasattr(panel, "reproductor"):
                panel.reproductor.stop()
                panel.reproductor.setSource(QUrl())
            self.espacio_trabajo.removeWidget(panel)
            panel.deleteLater()
            self._paneles.remove(panel)
        self.marcar_vista()
        from .dialogo_almacenamiento import DialogoAlmacenamiento

        dialogo = DialogoAlmacenamiento(self, TRABAJOS, PROYECTOS)
        dialogo.exec()
        previsualizacion.CACHE.clear()

    def configurar_herramientas_video(self):
        if self.trabajador and self.trabajador.isRunning():
            return
        panel = self.espacio_trabajo.currentWidget()
        if getattr(panel, "cargando", False) or any(
            t and t.isRunning()
            for t in (
                getattr(panel, "trabajador", None),
                getattr(panel, "tarea", None),
                getattr(panel, "_lector_vista", None),
            )
        ):
            self.statusBar().showMessage(
                "Espera a que termine la operación de esta vista antes de cambiar las herramientas de video.",
                6000,
            )
            return
        from . import herramientas_video

        if herramientas_video.configurar(self):
            self.iniciar_tarea(lambda p, c: motor.detectar_equipo(), self.recursos_listos)

    def reubicar_originales(self):
        """Permite elegir otra copia de los originales del proyecto guardado."""
        self.abrir_proyecto(self._ruta_proyecto, reubicar=True)

    def abrir_proyecto(self, ruta=None, reubicar=False):
        """Carga la configuración y recupera el trabajo guardado si continúa disponible.

        Una sesión sin análisis recuperable conserva su fuente y controles.
        Los resultados asíncronos se aplican solo si la sesión aún los espera.
        """
        from . import proyecto

        if self.trabajador and self.trabajador.isRunning():
            self.statusBar().showMessage(
                "Pausa la estabilización antes de abrir otro proyecto.", 5000
            )
            return
        if not self.salir_panel():
            return
        if ruta and not isinstance(ruta, bool):
            ruta_proyecto = str(ruta)
        else:
            ruta_proyecto, _ = QFileDialog.getOpenFileName(
                self,
                "Abrir proyecto",
                str(PROYECTOS),
                "Proyecto bisagra (*.bisagra)",
            )
        if not ruta_proyecto:
            return
        try:
            datos = proyecto.cargar(ruta_proyecto)
        except Exception as e:
            self.mostrar_error(str(e))
            return
        fuente = datos["configuracion"].get("source")
        nueva_fuente = None
        if reubicar or (fuente and not Path(fuente).is_dir()):
            nueva_fuente = QFileDialog.getExistingDirectory(
                self,
                "Localizar las mismas fotos del proyecto",
                str(Path(ruta_proyecto).parent),
            )
            if not nueva_fuente:
                return
        self._aplicar_proyecto(ruta_proyecto, datos, nueva_fuente)

    def _aplicar_proyecto(self, ruta_proyecto, datos, nueva_fuente=None):
        """Aplica un proyecto después de localizar y verificar sus originales."""
        from . import proyecto

        self.nuevo_proyecto()
        self._ruta_proyecto = ruta_proyecto
        self._cargando_proyecto = True
        self._analisis_no_recuperado = datos.get("trabajo") or (
            ruta_proyecto if datos.get("estabilizacion") else None
        )
        config = datos["configuracion"]
        self.preparacion_imagen = config.get("preparacion_imagen")
        self.fuente.setText(config.get("source", ""))
        trabajo = datos.get("job")
        faltante_trabajo = bool(
            trabajo and not (estabilizacion.ruta_analisis(trabajo) / "run.json").is_file()
        )
        if faltante_trabajo:
            trabajo = None

        def ready(carga):
            nonlocal trabajo, config, faltante_trabajo
            recuperado, result = carga
            config = recuperado["configuracion"]
            trabajo = recuperado.get("job")
            if trabajo and not (estabilizacion.ruta_analisis(trabajo) / "run.json").is_file():
                trabajo = None
            faltante_trabajo = faltante_trabajo and not trabajo
            self._analisis_no_recuperado = datos.get("trabajo") if faltante_trabajo else None
            self.fuente.setText(config.get("source", ""))
            if trabajo:
                self.mostrar_resultado(result)
            elif result is not None:
                self.inventario_listo(result)
            if "preparacion_imagen" in config:
                self.preparacion_imagen = config["preparacion_imagen"]
            self.comparar_referencia_vecina.setChecked(
                bool(config.get("comparar_referencia_vecina", False))
            )
            self._zonas_busqueda_guardadas = config.get("busqueda_fisica")
            self.formato.setCurrentIndex(
                max(0, self.formato.findData(config.get("format", "super8")))
            )
            if not trabajo and not config.get("whole", True):
                inicio = config.get("start", 0)
                fin = min(
                    self.linea_tiempo.cantidad - 1,
                    inicio + config.get("count", 240) - 1,
                )
                self.linea_tiempo.establecer_tramo(inicio, fin, True)
                self.elegir_tramo(self.linea_tiempo.inicio_tramo, self.linea_tiempo.fin_tramo)
            self.indice_referencia.setValue(config.get("reference", 0))
            self.fps.setValue(config.get("playback_fps", 18))
            self.tareas_simultaneas.setValue(config.get("workers", self.tareas_simultaneas.value()))
            self.salida.setText(config.get("output", str(TRABAJOS)))
            self.setWindowTitle("bisagra · " + Path(ruta_proyecto).stem)
            self._cargando_proyecto = False
            preferencias.recordar_proyecto(ruta_proyecto)
            if faltante_trabajo:
                self.estado.setText(
                    "Proyecto recuperado: el análisis guardado no está disponible. Se cargaron la fuente y los ajustes. Vuelve a detectar las referencias para iniciar la estabilización."
                )

        def cargar(p, c):
            recuperado = proyecto.recuperar(datos, TRABAJOS, nueva_fuente)
            carpeta = recuperado.get("job")
            fuente = recuperado["configuracion"].get("source")
            if carpeta and (estabilizacion.ruta_analisis(carpeta) / "run.json").is_file():
                result = estabilizacion.abrir_estado(carpeta)
            else:
                result = motor.informacion_secuencia(fuente) if fuente else None
            return recuperado, result

        self.iniciar_tarea(cargar, ready)

    def exportar_datos(self):
        if not self.resultado or not self.resultado["rows"]:
            self.statusBar().showMessage(
                "Abre un trabajo con fotogramas medidos para exportar estabilización.",
                5000,
            )
            return
        if self._analizando:
            self._despues_pausa = self.exportar_datos
            self.pausar_trabajo()
            return
        if not self.salir_panel():
            return
        from .panel_exportar_datos import PanelExportarDatos

        self.reproductor.pause()
        self.integrar_panel(PanelExportarDatos(self.trabajo_activo, self))

    def invalidar(self, *args, motivo=None):
        """Invalida la propuesta física y registra qué cambio requiere otra comprobación."""
        self._revision_referencias += 1
        if self.propuesta is not None and motivo is None:
            p = self.propuesta
            if str(Path(self.fuente.text()).resolve()) != p["root"]:
                motivo = "Cambió la carpeta fuente."
            elif self.formato.currentData() != p["format"]:
                motivo = "Cambió el formato de película."
            elif self.indice_referencia.value() != p["reference_index"]:
                motivo = "Cambió el fotograma de referencia."
            else:
                return
        if self.propuesta is not None:
            self._preparando = True
            self._motivo_invalidacion = motivo or "Cambió la configuración de la fuente."
            self.imagen_referencia = None
            self.visor_fuente.vaciar(
                self._motivo_invalidacion + " Vuelve a detectar las referencias."
            )
            self.estado.setText(self._motivo_invalidacion)
            self.solicitar_fotograma_fuente()
        self.propuesta = None
        self.referencias.setRowCount(0)
        self.boton_analizar.setEnabled(False)
        self.boton_analizar.setToolTip("Define o detecta referencias en Fuente para estabilizar")

    def cambiar_fuente(self, *args):
        """Descarta solicitudes y vistas de la fuente anterior antes de cargar otra secuencia."""
        ruta = Path(self.fuente.text()).resolve() if self.fuente.text().strip() else None
        if ruta == self._fuente_actual:
            return
        self._fuente_actual = ruta
        self._zonas_busqueda_guardadas = None
        self._preparando = True
        self.imagen_previsualizacion = None
        self.imagen.clear()
        self.cancelar_lectura_fuente()
        self.invalidar(motivo="Cambió la carpeta fuente.")
        self.secuencia = None
        self.imagen_referencia = None
        self.visor_fuente.vaciar("Carga la nueva secuencia y elige un fotograma limpio.")
        self.etiqueta_inventario.setText("Carga / actualiza la secuencia de la carpeta elegida.")
        self.etiqueta_referencia.setText("Elige un fotograma limpio de esta secuencia.")

    def elegir_fuente(self):
        ruta = QFileDialog.getExistingDirectory(self, "Carpeta de originales", self.fuente.text())
        if ruta:
            self.fuente.setText(ruta)
            self.cargar_inventario()

    def cargar_inventario(self):
        """Solicita el inventario de la carpeta elegida sin bloquear el hilo de Qt."""
        raiz = self.fuente.text()
        self.iniciar_tarea(lambda p, c: motor.informacion_secuencia(raiz), self.inventario_listo)

    def inventario_listo(self, sequence):
        """Aplica el inventario recibido si corresponde a la fuente que sigue seleccionada."""
        if Path(sequence["root"]).resolve() != Path(self.fuente.text()).resolve():
            return
        self._preparando = True
        self.secuencia = sequence
        archivos = sequence["files"]
        self.invalidar(motivo="Se volvió a cargar la secuencia.")
        for control in (self.indice_referencia, self.deslizador_referencia):
            control.blockSignals(True)
        self.indice_referencia.setRange(0, len(archivos) - 1)
        self.deslizador_referencia.setRange(0, len(archivos) - 1)
        self.deslizador_referencia.setValue(self.indice_referencia.value())
        for control in (self.indice_referencia, self.deslizador_referencia):
            control.blockSignals(False)
        self.etiqueta_inventario.setText(
            f"{len(archivos):,} originales · {archivos[0]['name']} → {archivos[-1]['name']}"
        )
        self.preparar_intervalo(len(archivos))
        self.cambiar_referencia()
        self.estado.setText(
            "Elige un fotograma limpio. Arrastra para dibujar referencias o pulsa «Detectar referencias»."
        )

    def cambiar_referencia(self, *args):
        if self.secuencia:
            self._preparando = True
        self.invalidar()
        if self.secuencia:
            i = self.indice_referencia.value()
            self.etiqueta_referencia.setText(
                f"Referencia elegida: {i} · {self.secuencia['files'][i]['name']}"
            )
            self.solicitar_fotograma_fuente()

    def inventario_valido(self):
        if not self.secuencia or self.secuencia["root"] != str(Path(self.fuente.text()).resolve()):
            QMessageBox.information(
                self, "Secuencia", "Pulsa «Cargar / actualizar secuencia» primero."
            )
            return False
        return True

    def elegir_referencia(self):
        if not self.inventario_valido():
            return
        ruta, _ = QFileDialog.getOpenFileName(
            self,
            "Original limpio para fijar la referencia",
            self.secuencia["root"],
            "Imágenes (*.dng *.png *.tif *.tiff *.jpg *.jpeg)",
        )
        if not ruta:
            return
        elegido = Path(ruta).resolve()
        for i, entrada in enumerate(self.secuencia["files"]):
            if (Path(self.secuencia["root"]) / entrada["name"]).resolve() == elegido:
                if self.indice_referencia.value() == i:
                    self.solicitar_fotograma_fuente()
                else:
                    self.indice_referencia.setValue(i)
                return
        QMessageBox.warning(self, "Referencia", "Elige un original de la carpeta cargada.")

    def cancelar_lectura_fuente(self):
        self._solicitud_fuente = None
        self._reloj_fuente.stop()

    def solicitar_fotograma_fuente(self, ordinal=None):
        """Programa la lectura más reciente del visor, agrupando cambios rápidos de selección."""
        if (
            not self.secuencia
            or Path(self.secuencia["root"]).resolve() != Path(self.fuente.text()).resolve()
        ):
            return
        if not 0 <= self.indice_referencia.value() < len(self.secuencia["files"]):
            return
        self._revision_fuente += 1
        indice = (
            self.indice_referencia.value()
            if ordinal is None
            else max(0, min(ordinal, len(self.secuencia["files"]) - 1))
        )
        entrada = self.secuencia["files"][indice]
        self._solicitud_fuente = (
            self._revision_fuente,
            self.secuencia["root"],
            entrada,
            ordinal,
        )
        if ordinal is None:
            self.imagen_referencia = None
            self.visor_fuente.vaciar("Cargando referencia: " + entrada["name"] + "…")
            if self._preparando:
                self.imagen_previsualizacion = None
                self.visor.setCurrentIndex(0)
                self.imagen.setText("Cargando referencia: " + entrada["name"] + "…")
        self._reloj_fuente.start()

    def leer_fotograma_fuente(self):
        """Inicia una lectura de fuente si no hay otra en curso y conserva su identidad."""
        if self._solicitud_fuente is None or (
            self._lector_fuente and self._lector_fuente.isRunning()
        ):
            return
        if self._solicitud_fuente == self._solicitud_fuente_iniciada:
            return
        solicitud = self._solicitud_fuente
        _, raiz, entrada, ordinal = solicitud
        self._solicitud_fuente_iniciada = solicitud
        self._lector_fuente = Trabajador(
            lambda p, c: previsualizacion.vista_original(raiz, entrada, 1200, motor.leer_verificado)
        )
        self._lector_fuente.terminada.connect(
            lambda resultado: (
                self.mostrar_fotograma_previo(resultado, ordinal)
                if solicitud == self._solicitud_fuente
                else None
            )
        )
        self._lector_fuente.fallida.connect(
            lambda mensaje: (
                self.visor_fuente.vaciar(mensaje) if solicitud == self._solicitud_fuente else None
            )
        )
        self._lector_fuente.finished.connect(
            lambda: (
                QTimer.singleShot(0, self.leer_fotograma_fuente)
                if self._solicitud_fuente is not None and solicitud != self._solicitud_fuente
                else None
            )
        )
        self._lector_fuente.start()

    def mostrar_fotograma_fuente(self, result):
        """Muestra una lectura solo si sigue correspondiendo a la fuente y selección vigentes."""
        self._revision_referencias += 1
        g, metadatos = result
        pic = (
            cv2.cvtColor(g, cv2.COLOR_BGR2RGB)
            if g.ndim == 3
            else cv2.cvtColor(np.uint8(np.clip(g, 0, 1) ** (1 / 2.2) * 255), cv2.COLOR_GRAY2RGB)
        )
        self.imagen_referencia = QImage(
            pic.data, pic.shape[1], pic.shape[0], pic.strides[0], QImage.Format_RGB888
        ).copy()
        self.visor_fuente.mostrar(self.imagen_referencia)
        self.visor_fuente.editar(
            bool(self.secuencia) and not bool(self.trabajador and self.trabajador.isRunning())
        )
        if self._preparando:
            self.mostrar_preparacion()

    def mostrar_fotograma_previo(self, result, ordinal):
        """Presenta un cuadro de fuente con las referencias vigentes de la propuesta."""
        if ordinal is None:
            self.mostrar_fotograma_fuente(result)
            return
        g, _ = result
        rgb = (
            cv2.cvtColor(g, cv2.COLOR_BGR2RGB)
            if g.ndim == 3
            else cv2.cvtColor(np.uint8(np.clip(g, 0, 1) ** (1 / 2.2) * 255), cv2.COLOR_GRAY2RGB)
        )
        self.imagen_previsualizacion = QImage(
            rgb.data, rgb.shape[1], rgb.shape[0], rgb.strides[0], QImage.Format_RGB888
        ).copy()
        self.visor.setCurrentIndex(0)
        self.ajustar_previsualizacion()
        self.linea_tiempo.establecer_actual(ordinal)
        self.etiqueta_fotograma.setText(
            self.secuencia["files"][ordinal]["name"]
            + f" · índice {ordinal} · Original, sin estabilizar."
        )
        self.etiqueta_fotograma.setStyleSheet("")

    def elegir_destino(self):
        ruta = QFileDialog.getExistingDirectory(self, "Destino de las pruebas", self.salida.text())
        if ruta:
            self.salida.setText(ruta)

    def marcar_ocupado(self, ocupado):
        """Habilita los controles compatibles con la etapa y la tarea que está en curso."""
        self._ocupado_ui = ocupado
        self.boton_preparacion.setEnabled(not ocupado)
        for w in [
            self.elegir,
            self.elegir_salida,
            self.detectar_referencias,
            self.detectar_en_recuadros,
            self.comparar_referencia_vecina,
            self.boton_analizar,
            self.abrir,
            self.fuente,
            self.formato,
            self.cadencias,
            self.start,
            self.cantidad,
            self.salida,
            self.tareas_simultaneas,
            self.fps,
            self.referencias,
            self.boton_exportar,
            self.exportar_analisis,
            self.cargar_secuencia,
            self.secuencia_completa,
            self.indice_referencia,
            self.deslizador_referencia,
            self.archivo_referencia,
            self.observar,
        ]:
            w.setEnabled(not ocupado)
        self.boton_analizar.setEnabled(
            not ocupado and not self._analizando and bool(self.propuesta)
        )
        self.boton_analizar.setToolTip(
            "Iniciar la estabilización con las referencias elegidas"
            if self.propuesta
            else "Define o detecta referencias en Fuente para estabilizar"
        )
        self.estado.hide()
        if not ocupado:
            self.start.setEnabled(not self.secuencia_completa.isChecked())
            self.cantidad.setEnabled(not self.secuencia_completa.isChecked())
        self.cancelacion.setEnabled(ocupado and not self._analizando)
        self.cancelacion.setVisible(ocupado and not self._analizando)
        self.limpiar.setEnabled(not ocupado and self.trabajo_activo is not None)
        self.linea_tiempo.tramo_editable = not ocupado and bool(
            self.propuesta or (self._preparando and self.secuencia)
        )
        self.linea_tiempo.update()
        if hasattr(self, "botones_vista"):
            for clave in ("revision", "datos", "exportar_video"):
                self.botones_vista[clave].setEnabled(
                    bool(self.resultado and self.resultado.get("rows"))
                )
                motivo = (
                    ""
                    if self.botones_vista[clave].isEnabled()
                    else "Disponible al tener fotogramas analizados"
                )
                self.botones_vista[clave].setToolTip(motivo)
                self.botones_vista[clave].setAccessibleDescription(motivo)
            self.visor_fuente.editar(
                not ocupado
                and bool(self.propuesta or (self.secuencia and self.imagen_referencia is not None))
            )
        self.boton_pausa.setEnabled(ocupado and self._analizando)
        tiene_filas = bool(self.resultado and self.resultado.get("rows"))
        self.boton_reanudar.setEnabled(
            not ocupado
            and self.trabajo_activo is not None
            and not (self.resultado or {}).get("complete", True)
        )
        self.boton_pausa.setVisible(self.boton_pausa.isEnabled())
        self.boton_reanudar.setVisible(self.boton_reanudar.isEnabled())
        propiedad_visual(self.boton_reanudar, "principal", self.boton_reanudar.isEnabled())
        self.boton_exportar_avance.setEnabled(tiene_filas and (not ocupado or self._analizando))
        self.boton_revisar.setEnabled(tiene_filas and not ocupado)
        self.revisar_aqui.setEnabled(tiene_filas and not ocupado)
        self.comparacion_adicional.setEnabled(
            tiene_filas and not ocupado and (self.resultado or {}).get("complete", False)
        )
        self.boton_adaptable.setEnabled(tiene_filas and not ocupado)
        self.reproducir.setEnabled(
            bool(self.ordinales_reproduccion()) and (not ocupado or self._analizando)
        )
        self.deslizador.setEnabled(
            (tiene_filas or (self._preparando and self.secuencia is not None))
            and (not ocupado or self._analizando)
        )
        self.linea_tiempo.setEnabled(
            self.deslizador.isEnabled() or self.linea_tiempo.tramo_editable
        )
        self.previous.setEnabled(tiene_filas and not ocupado)
        self.next.setEnabled(tiene_filas and not ocupado)
        self.problema.setEnabled(tiene_filas and not ocupado)
        if self._preparando and self.secuencia and not ocupado:
            self.previous.setEnabled(True)
            self.next.setEnabled(True)
        if hasattr(self, "accion_recuperar"):
            self.accion_recuperar.setEnabled(not ocupado)
            self.accion_almacenamiento.setEnabled(not ocupado)
            self.accion_herramientas_video.setEnabled(not ocupado)
        if self._analizando:
            self.previous.setEnabled(tiene_filas)
            self.next.setEnabled(tiene_filas)
            self.problema.setEnabled(tiene_filas)
        self.refrescar_conteo()

    def iniciar_tarea(self, fn, success):
        """Conecta un trabajador al progreso, la cancelación y el receptor de resultado.

        La función recibida se ejecuta fuera del hilo de interfaz. El receptor
        y los controles se actualizan mediante señales de Qt.
        """
        self.pausar_reproduccion()
        self.marcar_ocupado(True)
        self.progreso.reiniciar(
            95 * len(self.resultado["rows"]) / max(1, self.resultado["spec"]["selection"]["count"])
            if self._analizando and self.resultado
            else 0
        )
        self._conteo_total = self.cantidad.value()
        self._conteo_procesados = (
            len(self.resultado["rows"]) if self._analizando and self.resultado else 0
        )
        self.refrescar_conteo()
        self.trabajador = Trabajador(fn)
        self.trabajador.progreso.connect(self.actualizar_progreso)
        self.trabajador.fotograma.connect(self.mostrar_avance_visual)
        self.trabajador.terminada.connect(success)
        self.trabajador.fallida.connect(self.mostrar_error)
        self.trabajador.conteo.connect(
            lambda p, t, actual=self.trabajador: (
                self.actualizar_conteo(p, t)
                if actual is self.trabajador and self._analizando
                else None
            )
        )
        self.trabajador.finished.connect(self.terminar_tarea)
        self.trabajador.start()

    def terminar_tarea(self):
        """Libera el estado ocupado cuando el trabajador terminó realmente."""
        self._analizando = False
        self.marcar_ocupado(False)
        if self._despues_pausa:
            accion = self._despues_pausa
            self._despues_pausa = None
            QTimer.singleShot(0, accion)
        elif (
            not self._preparando
            and self.resultado
            and self.resultado["rows"]
            and not self.resultado.get("preview_available")
        ):
            QTimer.singleShot(
                0,
                lambda: self.seleccionar_ordinal(
                    self.ordinal_elegido
                    if self.ordinal_elegido is not None
                    else self.resultado["rows"][0]["ordinal"]
                ),
            )

    def actualizar_progreso(self, n, text):
        self.progreso.establecer(n)
        if not self._analizando:
            self.estado.setText(text)

    def mostrar_error(self, text):
        self._cargando_proyecto = False
        if (
            self.trabajo_activo
            and not (estabilizacion.ruta_analisis(self.trabajo_activo) / "run.json").is_file()
        ):
            self.trabajo_activo = None
            self.reloj_observacion.stop()
        self.estado.setText(text)
        self.estado.show()
        if self.trabajo_activo:
            QTimer.singleShot(0, self.consultar_progreso)
        QMessageBox.warning(self, "No se pudo completar la operación", text)

    def recursos_listos(self, equipo):
        self.equipo = equipo
        self.tareas_simultaneas.setValue(equipo["recommended_workers"])
        self.recursos.setText(
            f"{equipo['logical_cpus']} procesadores lógicos · {equipo['gpu']} · vídeo: {equipo['encoder']}"
        )
        self.estado.setText(
            "Elige una secuencia y una muestra. La GPU codifica la previsualización; el análisis usa CPU en paralelo."
        )

    def preparar_imagen_motor(self):
        """Abre los ajustes de intensidad y solicita revalidación si el operador los aplica."""
        from bisagra.preparacion import validar_preparacion

        from .dialogo_preparacion import DialogoPreparacion

        if self._analizando:
            return
        if self.secuencia:
            raiz = self.secuencia["root"]
            entrada = self.secuencia["files"][self.indice_referencia.value()]
        elif self.resultado:
            especificacion = self.resultado["spec"]
            raiz = especificacion["source_root"]
            nombre = Path(especificacion["calibration"]["reference_file"]).name
            entrada = next(
                e
                for e in (especificacion.get("source_files") or motor.inventario(raiz))
                if e["name"] == nombre
            )
        else:
            self.estado.setText(
                "Carga una secuencia y elige el fotograma que quieres inspeccionar."
            )
            return
        regiones = (
            [p.get("display_roi", p["anchor"]["roi"]) for p in self.propuesta["proposals"]]
            if self.propuesta
            else []
        )
        dialogo = DialogoPreparacion(raiz, entrada, self.preparacion_imagen, regiones, self)
        if dialogo.exec() == DialogoPreparacion.Accepted:
            nuevos = dialogo.valores()
            if nuevos != validar_preparacion(self.preparacion_imagen):
                self.preparacion_imagen = nuevos
                self.invalidar(
                    motivo="Cambió la preparación de imagen. Vuelve a detectar las referencias."
                )
                self.estado.setText(
                    "Preparación aplicada a la próxima detección. Detecta las referencias para comprobarla; el análisis guardado conserva sus medidas."
                )
                if self._ruta_proyecto:
                    self.guardar_proyecto()
        dialogo.deleteLater()

    def detectar_en_zonas(self):
        """Detecta dentro de las zonas dibujadas conservando las referencias comprobadas."""
        zonas = None
        raiz = str(Path(self.fuente.text()).resolve())
        propuesta_actual = self.propuesta and self.propuesta["root"] == raiz
        editada = propuesta_actual and any(
            p.get("manual_pending") for p in self.propuesta["proposals"]
        )
        if (
            self._zonas_busqueda_guardadas
            and self._zonas_busqueda_guardadas.get("source") == raiz
            and not editada
        ):
            zonas = self._zonas_busqueda_guardadas.get("zones")
        elif propuesta_actual:
            zonas = [list(p["anchor"]["roi"]) for p in self.propuesta["proposals"]]
        if not zonas:
            self.estado.setText(
                "Dibuja primero uno o varios recuadros con margen sobre el soporte físico. Pueden contener varias perforaciones."
            )
            self.estado.show()
            return
        self.detectar(zonas_fisicas=zonas)

    def detectar(self, marcado=False, *, zonas_fisicas=None):
        """Solicita propuestas físicas con la fuente, preparación y referencia de la sesión."""
        if not self.inventario_valido():
            return
        raiz = self.fuente.text()
        inicio = 0
        cantidad = None
        formato = self.formato.currentData()
        tareas = self.tareas_simultaneas.value()
        ref = self.indice_referencia.value()
        comparar_vecinos = self.comparar_referencia_vecina.isChecked()
        preparacion = dict(self.preparacion_imagen) if self.preparacion_imagen else None
        anterior = self.propuesta

        def recibir(propuesta):
            # Una búsqueda auxiliar no debe borrar referencias ya comprobadas.
            # Las ediciones y los cambios de fuente, preparación o referencia
            # requieren una nueva validación y no admiten reutilizar la anterior.
            comparable = (
                zonas_fisicas is not None
                and anterior is not None
                and self.propuesta is anterior
                and anterior["root"] == propuesta["root"]
                and anterior["files"] == propuesta["files"]
                and anterior["reference_index"] == ref
                and anterior["format"] == formato
                and anterior.get("preparacion_imagen") == preparacion
                and all(
                    p.get("calibration") and not p.get("manual_pending")
                    for p in anterior["proposals"]
                )
            )
            if comparable and len(propuesta["proposals"]) < len(anterior["proposals"]):
                self.estado.setText(
                    f"La búsqueda en recuadros encontró {len(propuesta['proposals'])} referencias; "
                    f"se conservan las {len(anterior['proposals'])} referencias anteriores ya comprobadas."
                )
                self.estado.show()
                return
            self.mostrar_propuestas(propuesta)

        self.iniciar_tarea(
            lambda p, c: motor.detectar(
                raiz,
                inicio,
                cantidad,
                formato,
                tareas,
                p,
                c,
                indice_referencia=ref,
                preparacion=preparacion,
                zonas_fisicas=zonas_fisicas,
                comparar_vecinos=comparar_vecinos,
            ),
            recibir,
        )

    def mostrar_propuestas(self, propuesta):
        """Aplica propuestas y referencia efectiva, y actualiza sus recuadros y selección."""
        self.cancelar_lectura_fuente()
        self._preparando = True
        if self.linea_tiempo.cantidad != len(propuesta["files"]):
            self.preparar_intervalo(len(propuesta["files"]))
        propuesta["whole"] = self.secuencia_completa.isChecked()
        self._motivo_invalidacion = None
        self.propuesta = propuesta
        seleccion = propuesta.get("reference_selection", {})
        zonas = seleccion.get("physical_zones")
        self._zonas_busqueda_guardadas = (
            {"source": propuesta["root"], "zones": zonas} if zonas else None
        )
        for control in (self.indice_referencia, self.deslizador_referencia):
            control.blockSignals(True)
            control.setValue(propuesta["reference_index"])
            control.blockSignals(False)
        self.etiqueta_referencia.setText(
            f"Referencia preparada: {propuesta['reference_index']} · {propuesta['files'][propuesta['reference_index']]['name']}"
        )
        self.referencias.setRowCount(len(propuesta["proposals"]))
        pic = (
            cv2.cvtColor(propuesta["display_image"], cv2.COLOR_BGR2RGB)
            if "display_image" in propuesta
            else cv2.cvtColor(
                np.uint8(np.clip(propuesta["image"], 0, 1) ** (1 / 2.2) * 255),
                cv2.COLOR_GRAY2RGB,
            )
        )
        self.imagen_referencia = QImage(
            pic.data, pic.shape[1], pic.shape[0], pic.strides[0], QImage.Format_RGB888
        ).copy()
        self.visor_fuente.mostrar(self.imagen_referencia)
        self.refrescar_regiones()
        self.ir_fuente()
        self.estado.setText(
            f"Referencia: {propuesta['files'][propuesta['reference_index']]['name']}. Arrastra para añadir; selecciona para mover, ajustar o borrar. Se procesarán {propuesta['count']:,} fotogramas."
        )
        if (
            seleccion.get("requested_index") is not None
            and seleccion["requested_index"] != propuesta["reference_index"]
        ):
            self.etiqueta_referencia.setText(
                self.etiqueta_referencia.text() + f" (solicitada: {seleccion['requested_index']})"
            )
            self.estado.setText(
                f"Se preparó el cuadro {propuesta['reference_index']} en lugar del {seleccion['requested_index']}: ofrece mejor cobertura en las muestras. Revisa los recuadros antes de estabilizar."
            )
            self.estado.show()

    def ajustar_previsualizacion(self):
        if self.imagen_previsualizacion:
            self.imagen.setPixmap(
                QPixmap.fromImage(self.imagen_previsualizacion).scaled(
                    self.imagen.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation
                )
            )

    def resizeEvent(self, e):
        super().resizeEvent(e)
        QTimer.singleShot(0, self.ajustar_previsualizacion)

    def analizar(self):
        """Valida las referencias actuales antes de iniciar un trabajo recuperable.

        La continuación espera a que termine el trabajador de validación;
        una propuesta de otra fuente o preparación no se reutiliza silenciosamente.
        """
        if self._analizando or (self.trabajador and self.trabajador.isRunning()):
            return
        if not self.salir_panel():
            return
        if not self.propuesta:
            motivo = getattr(self, "_motivo_invalidacion", None)
            QMessageBox.information(
                self,
                "Referencias",
                (motivo + "\n" if motivo else "")
                + "En Fuente, dibuja las referencias sobre la imagen o pulsa «Detectar referencias». Después inicia la estabilización.",
            )
            return
        if any(p.get("manual_pending") for p in self.propuesta["proposals"]):

            def aplicar(actualizada):
                self.propuesta = actualizada
                # El análisis comienza desde finished, cuando la validación ya
                # liberó su trabajador; un temporizador de cero no lo garantiza.
                self._despues_pausa = self.analizar

            self.iniciar_tarea(lambda p, c: motor.validar_ediciones(self.propuesta, p, c), aplicar)
            return
        elegido = [
            i
            for i in range(self.referencias.rowCount())
            if self.referencias.item(i, 0).checkState() == Qt.Checked
        ]
        if not elegido:
            QMessageBox.information(
                self, "Referencias", "Selecciona al menos una propuesta fiable."
            )
            return
        propuesta = {
            **self.propuesta,
            "start": 0 if self.secuencia_completa.isChecked() else self.start.value(),
            "count": (
                len(self.propuesta["files"])
                if self.secuencia_completa.isChecked()
                else self.cantidad.value()
            ),
        }
        tareas = self.tareas_simultaneas.value()
        fps = self.fps.value()
        equipo = self.equipo
        salida = Path(self.salida.text()) / (
            time.strftime("%Y%m%d-%H%M%S") + "-" + str(time.time_ns() % 1000000)
        )
        preferencias.recordar_carpeta(salida.parent)
        self.trabajo_activo = str(salida)
        self._analisis_no_recuperado = str(salida)
        self.resultado = None
        self.ordinal_elegido = None
        self.reproductor.setSource(QUrl())
        self._cache_estabilizacion = {}
        self._analizando = True
        self._seguir_avance = True
        self._preparando = False
        self.reloj_observacion.start()
        self.iniciar_tarea(
            lambda p, c: motor.ejecutar(
                propuesta,
                elegido,
                salida,
                tareas,
                fps,
                equipo,
                p,
                c,
                crear_previsualizacion=False,
                previsualizacion_en_vivo=True,
            ),
            self.mostrar_resultado,
        )

    def mostrar_resultado(self, result):
        """Presenta el estado final y descarta consultas de progreso iniciadas antes de recibirlo."""
        if "spec" not in result:
            result = estabilizacion.abrir_estado(result["job"])
        self.preparacion_imagen = result["spec"]["calibration"]["profile"].get("preparacion_imagen")
        seleccion_referencia = (
            result["spec"]["calibration"]["profile"].get("preparacion_referencias") or {}
        )
        zonas = seleccion_referencia.get("physical_zones")
        self._zonas_busqueda_guardadas = (
            {"source": result["spec"]["source_root"], "zones": zonas} if zonas else None
        )
        self._preparando = False
        self._tramo_personalizado = False
        self.trabajo_activo = result["job"]
        self._analisis_no_recuperado = None
        preferencias.recordar_carpeta(Path(self.trabajo_activo).parent)
        self.actualizar_estabilizacion(result)
        self.fuente.setText(result["spec"]["source_root"])
        self._preparando = False
        especificacion = result["spec"]
        seleccion = especificacion["selection"]
        ref = especificacion.get("execution", {}).get("reference_index")
        if ref is not None:
            for control in [self.indice_referencia, self.deslizador_referencia]:
                control.blockSignals(True)
                control.setRange(0, max(ref, seleccion["start"] + seleccion["count"] - 1))
                control.setValue(ref)
                control.blockSignals(False)
        for control, valor in [
            (self.start, seleccion["start"]),
            (self.cantidad, seleccion["count"]),
            (
                self.secuencia_completa,
                seleccion["start"] == 0
                and seleccion["count"] == especificacion.get("source_inventory_count"),
            ),
        ]:
            control.blockSignals(True)
            if isinstance(control, QCheckBox):
                control.setChecked(valor)
            else:
                control.setValue(valor)
            control.blockSignals(False)
        if isinstance(result["fps"], int):
            self.fps.setValue(result["fps"])
        self.etiqueta_referencia.setText(
            "Referencia guardada: " + Path(result["spec"]["calibration"]["reference_file"]).name
        )
        self.etiqueta_inventario.setText(
            f"Trabajo abierto: {len(result['rows']):,} cuadros medidos de {result['progress'].get('selected', result['spec']['selection']['count']):,} seleccionados"
        )
        if result["rows"]:
            self.reproductor.setSource(QUrl())
            self.visor.setCurrentIndex(0)
            self.seleccionar_ordinal(result["rows"][0]["ordinal"])
        if result.get("complete") or result.get("paused"):
            self.reloj_observacion.stop()
        self.estado.setText(
            "Estabilización pausada."
            if result.get("paused")
            else ("Estabilización terminada." if result.get("complete") else "Análisis abierto.")
        )
        if self._ruta_proyecto and not self._cargando_proyecto:
            self.guardar_proyecto()

    def abrir_resultado(self):
        ruta = QFileDialog.getExistingDirectory(
            self, "Carpeta de una prueba nativa guardada", self.salida.text()
        )
        if ruta:
            self.iniciar_tarea(
                lambda p, c: estabilizacion.abrir_estado(ruta), self.mostrar_resultado
            )

    def abrir_parcial(self):
        if self.trabajador and self.trabajador.isRunning():
            return
        if not self.salir_panel():
            return
        ruta = QFileDialog.getExistingDirectory(
            self,
            "Recuperar análisis sin proyecto: carpeta de medidas",
            self.salida.text(),
        )
        if ruta:

            def recuperado(resultado):
                self._ruta_proyecto = None
                self.ordinal_elegido = None
                self._cache_estabilizacion = {}
                self.setWindowTitle("bisagra · Análisis recuperado sin proyecto")
                self.mostrar_resultado(resultado)
                if not resultado.get("complete") and not resultado.get("paused"):
                    self.reloj_observacion.start()

            self.iniciar_tarea(lambda p, c: estabilizacion.abrir_estado(ruta), recuperado)

    def consultar_progreso(self):
        """Observa el trabajo activo sin escribir y evita aplicar instantáneas obsoletas."""
        if (
            not self.trabajo_activo
            or not estabilizacion.ruta_analisis(self.trabajo_activo).joinpath("run.json").exists()
        ):
            return
        if self._consulta and self._consulta.isRunning():
            return
        trabajo = self.trabajo_activo
        cache = self._cache_estabilizacion
        resultado_al_consultar = self.resultado
        self._consulta = Trabajador(lambda p, c: estabilizacion.abrir_estado(trabajo, cache))
        self._consulta.terminada.connect(
            lambda r: (
                self.actualizar_estabilizacion(r)
                # Una lectura iniciada antes de mostrar el resultado final no
                # puede sustituirlo por la instantánea incompleta que leyó.
                if self.trabajo_activo == trabajo and self.resultado is resultado_al_consultar
                else None
            )
        )
        self._consulta.start()

    def actualizar_estabilizacion(self, result):
        """Actualiza medidas, segmentos y controles sin reconstruir las vistas innecesariamente."""
        if self.trabajo_activo and str(Path(result["job"]).resolve()) != str(
            Path(self.trabajo_activo).resolve()
        ):
            return
        if (
            self._preparando
            and Path(result["spec"]["source_root"]).resolve() != Path(self.fuente.text()).resolve()
        ):
            return
        primer_resultado = self.resultado is None
        self.resultado = result
        filas = result["rows"]
        especificacion = result["spec"]
        state = result["progress"]
        seleccionados = state.get("selected", especificacion["selection"]["count"])
        if primer_resultado and self._analizando:
            self.ir_estabilizacion()
        if (
            primer_resultado
            and self._analizando
            and self._ruta_proyecto
            and not self._cargando_proyecto
        ):
            self.guardar_proyecto()
        self._indice_filas = {r["ordinal"]: i for i, r in enumerate(filas)}
        self.deslizador.setRange(0, max(0, len(filas) - 1))
        pendiente = sum(revision.necesita_revision(r) for r in filas)
        self.linea_tiempo.establecer_filas(
            0,
            especificacion.get(
                "source_inventory_count",
                especificacion["selection"]["start"] + seleccionados,
            ),
            filas,
        )
        if self._analizando or not self._tramo_personalizado:
            self.linea_tiempo.establecer_tramo(
                especificacion["selection"]["start"],
                especificacion["selection"]["start"] + seleccionados - 1,
                False,
            )
            self.start.setValue(especificacion["selection"]["start"])
            self.cantidad.setValue(seleccionados)
        if self.ordinal_elegido is None and filas:
            self.ordinal_elegido = filas[0]["ordinal"]
        self.linea_tiempo.establecer_actual(self.ordinal_elegido)
        actual = next((r for r in filas if r["ordinal"] == self.ordinal_elegido), None)
        if actual:
            self.mostrar_estado_fotograma(actual)
        self.boton_revisar.setText(
            f"Revisar pendientes ({pendiente})…" if pendiente else "Revisar cuadros…"
        )
        self.revisar_aqui.setEnabled(
            bool(filas) and not (self.trabajador and self.trabajador.isRunning())
        )
        self.progreso.establecer(
            100 if result.get("complete") else 95 * len(filas) / max(1, seleccionados)
        )
        self.segmentos.setRowCount(len(result["segments"]))
        for i, s in enumerate(result["segments"]):
            parte = filas[s["start_index"] : s["end_index_exclusive"]]
            n = sum(revision.necesita_revision(r) for r in parte)
            for j, value in enumerate(
                [
                    s["first_file"] + " → " + s["last_file"],
                    MOTIVOS.get(s["trigger"], s["trigger"]),
                    f"{n} pendientes de {len(parte)} cuadros",
                ]
            ):
                elemento = QTableWidgetItem(value)
                if j == 2:
                    faltante = sum(revision.estado_revision(r) == "review" for r in parte)
                    aviso = sum(revision.estado_revision(r) == "warning" for r in parte)
                    elemento.setToolTip(
                        f"{faltante} sin corrección válida y {aviso} avisos con corrección. Haz clic para revisar el primer pendiente."
                        if n
                        else "Este tramo no tiene decisiones pendientes."
                    )
                self.segmentos.setItem(i, j, elemento)
        ocupado = bool(self.trabajador and self.trabajador.isRunning())
        self.marcar_ocupado(ocupado)

    def pausar_trabajo(self):
        """Solicita una pausa que el coordinador confirma en un punto recuperable."""
        if self.trabajador and self._analizando:
            self.trabajador.cancelacion.pausa_solicitada.set()
            self.boton_pausa.setEnabled(False)
            self.estado.setText(
                "Guardando el bloque en curso y cerrando su vídeo. La pausa libera las tareas; no descarta medidas."
            )

    def reanudar_trabajo(self):
        """Continúa el trabajo activo con la concurrencia elegida y su calibración guardada."""
        if (
            not self.trabajo_activo
            or not self.resultado
            or (self.trabajador and self.trabajador.isRunning())
        ):
            return
        self._preparando = False
        self._seguir_avance = True
        trabajo = self.trabajo_activo
        tareas = self.tareas_simultaneas.value()
        self._analizando = True

        def continuar(progreso, control):
            return estabilizacion.continuar_trabajo(trabajo, tareas, progreso, control)

        self.reloj_observacion.start()
        self.iniciar_tarea(continuar, self.mostrar_resultado)

    def exportar_avance(self):
        """Pausa si hace falta y congela un tramo confirmado para su entrega independiente."""
        if self._analizando:
            self._despues_pausa = self.exportar_avance
            self.pausar_trabajo()
            return
        if not self.resultado or not self.resultado["rows"]:
            return
        grupos = estabilizacion.agrupar_tramos(
            self.resultado.get("raw_rows", self.resultado["rows"])
        )
        index = 0
        if len(grupos) > 1:
            etiquetas = [
                f"{g[0]['source']['name']} → {g[-1]['source']['name']} · {len(g)} cuadros"
                for g in grupos
            ]
            eleccion, ok = QInputDialog.getItem(
                self,
                "Avance medido",
                "Selecciona un tramo continuo ya medido:",
                etiquetas,
                0,
                False,
            )
            if not ok:
                return
            index = etiquetas.index(eleccion)
        fuente = self.trabajo_activo
        preferencias.recordar_carpeta(self.salida.text())
        destino = Path(self.salida.text()) / (
            "avance-" + time.strftime("%Y%m%d-%H%M%S") + "-" + str(time.time_ns() % 1000000)
        )
        self.iniciar_tarea(
            lambda p, c: estabilizacion.congelar_avance(fuente, destino, index),
            lambda ruta: self.mostrar_exportar_video(ruta),
        )

    def revisar_fotograma(self, scope_ordinals=None, pending_first=False):
        """Abre la revisión en el ordinal elegido y sincroniza el resultado con la sesión."""
        if not self.resultado or not self.resultado["rows"]:
            return
        if self._analizando:
            self._despues_pausa = lambda: self.revisar_fotograma(scope_ordinals, pending_first)
            self.pausar_trabajo()
            return
        if not self.salir_panel():
            return
        from .dialogo_revision import DialogoRevision

        ordinal = self.ordinal_elegido
        if pending_first:
            ordinal = next(
                (
                    r["ordinal"]
                    for r in self.resultado["rows"]
                    if revision.estado_revision(r) == "review"
                ),
                next(
                    (r["ordinal"] for r in self.resultado["rows"] if revision.necesita_revision(r)),
                    ordinal,
                ),
            )
        self.reproductor.pause()
        dialogo = DialogoRevision(
            self.trabajo_activo, ordinal, self, self.resultado, scope_ordinals
        )
        dialogo.decisions_changed.connect(self.consultar_progreso)
        self.integrar_panel(dialogo)

    def mostrar_estado_fotograma(self, fila, note=""):
        estado = revision.estado_revision(fila)
        titulo = {
            "accepted": "Aceptado automáticamente",
            "approve": "Validado visualmente",
            "manual": "Corrección manual",
            "keep": "Conservado sin estabilizar",
            "exclude": "Excluido del vídeo",
            "warning": "Aviso con corrección disponible",
            "review": "Sin corrección válida",
        }.get(estado, "Sin medir")
        ensayo = fila.get("adaptive_estimation")
        if ensayo:
            detalle = (
                f"Experimental · giro medido {ensayo['angle_deg']:+.3f}°"
                if ensayo.get("applied")
                else "Experimental · conserva la estabilización anterior"
            )
            note = detalle + ("\n" + note if note else "")
        self.etiqueta_fotograma.setText(
            f"{fila['source']['name']} · índice {fila['ordinal']} · {titulo}"
            + (f"\n{note}" if note else "")
        )
        fondo, texto = {
            "review": ("#fbe1dd", "#8b2828"),
            "warning": ("#fff0c2", "#674700"),
            "exclude": ("#eee5f3", "#68428a"),
        }.get(estado, ("#e2eee7", "#20533c"))
        self.etiqueta_fotograma.setStyleSheet(
            f"background:{fondo};color:{texto};padding:6px;border-left:3px solid {texto};"
        )
        self.visor.setToolTip(self.etiqueta_fotograma.text())

    def seleccionar_ordinal(self, ordinal, reproduciendo=False):
        """Sincroniza visores y navegación con un ordinal de la secuencia original.

        Reutiliza comparaciones cuando puede y solicita otra lectura cuando
        hace falta. Las lecturas pendientes no cambian la identidad del cuadro elegido.
        """
        if not reproduciendo:
            self.pausar_reproduccion()
            if self._analizando:
                self._seguir_avance = False
        if self._preparando and self.secuencia:
            self._ordinal_previo = ordinal
            self.deslizador.setValue(ordinal)
            self.solicitar_fotograma_fuente(ordinal)
            if reproduciendo:
                self._reloj_fuente.start(0)
            return
        self.ordinal_elegido = ordinal
        self.linea_tiempo.establecer_actual(ordinal)
        if not self.resultado:
            return
        filas = self.resultado["rows"]
        index = self._indice_filas.get(ordinal)
        if index is None:
            self.visor.setCurrentIndex(0)
            self.imagen_previsualizacion = None
            self.imagen.clear()
            self.imagen.setText(f"Fotograma {ordinal}: todavía no medido")
            self.etiqueta_fotograma.setText(f"Índice {ordinal}: todavía no medido.")
            self.etiqueta_fotograma.setStyleSheet("padding:6px;color:#55524c")
            return
        fila = filas[index]
        self.mostrar_estado_fotograma(fila)
        if not self.deslizador.isSliderDown():
            self.deslizador.setValue(index)
        if self.imagen_previsualizacion is None:
            self.imagen.setText("Cargando " + fila["source"]["name"] + "…")
        self.visor.setCurrentIndex(0)
        if self._lector_fotogramas and self._lector_fotogramas.isRunning():
            return
        trabajo = self.trabajo_activo
        raiz = self.resultado["spec"]["source_root"]
        dimensiones = self.resultado["spec"]["calibration"]["reference_meta"]["analysis_shape"]

        def representacion(p, c):
            from .exportacion import ruta_verificada

            ruta_verificada(raiz, fila)
            par = previsualizacion.par_guardado(trabajo, fila)
            if par is None:
                par = previsualizacion.par_original(raiz, fila, dimensiones)
                try:
                    previsualizacion.guardar_par(trabajo, fila, par)
                except OSError:
                    pass
            return trabajo, ordinal, par

        self._lector_fotogramas = Trabajador(representacion)
        self._lector_fotogramas.terminada.connect(self.mostrar_imagen_medida)
        self._lector_fotogramas.fallida.connect(lambda text: self.estado.setText(text))
        self._lector_fotogramas.start()
        self._lector_fotogramas.finished.connect(
            lambda: (
                self.seleccionar_ordinal(
                    self.ordinal_elegido,
                    reproduciendo=self.reproduccion_activa(),
                )
                if trabajo == self.trabajo_activo
                and self.ordinal_elegido is not None
                and self.visor.currentIndex() == 0
                and self.ordinal_elegido != ordinal
                else None
            )
        )

    def mostrar_imagen_medida(self, result):
        """Presenta una comparación guardada con el estado efectivo de revisión del cuadro."""
        trabajo, ordinal, pic = result
        if (
            self._preparando
            or trabajo != self.trabajo_activo
            or ordinal != self.ordinal_elegido
            or self.visor.currentIndex() == 1
        ):
            return
        rgb = cv2.cvtColor(pic, cv2.COLOR_BGR2RGB)
        self.imagen_previsualizacion = QImage(
            rgb.data, rgb.shape[1], rgb.shape[0], rgb.strides[0], QImage.Format_RGB888
        ).copy()
        self.visor.setCurrentIndex(0)
        self.ajustar_previsualizacion()

    def preparar_comparacion(self):
        """Regenera el vídeo de diagnóstico usando medidas existentes."""
        if not self.trabajo_activo:
            return
        self.reproductor.stop()
        self.reproductor.setSource(QUrl())
        trabajo = self.trabajo_activo
        self.iniciar_tarea(
            lambda p, c: estabilizacion.preparar_video(trabajo, "libx264", p, c),
            self.mostrar_resultado,
        )

    def probar_adaptable(self):
        """Abre un ensayo independiente de orientación física para el trabajo activo."""
        if not self.trabajo_activo:
            return
        if self.trabajador and self.trabajador.isRunning():
            return
        from .dialogo_adaptable import DialogoAdaptable

        self.pausar_reproduccion()
        try:
            dialogo = DialogoAdaptable(self.trabajo_activo, self.ordinal_elegido, self)
        except Exception as e:
            self.mostrar_error(str(e))
            return
        if dialogo.exec() and dialogo.resultado:
            # Abrir una comparación debe conservar el proyecto actual de la sesión.
            # El ensayo ya guardó su propio proyecto independiente.
            self._ruta_proyecto = dialogo.resultado["project"]
            self._cache_estabilizacion = {}
            self.mostrar_resultado(estabilizacion.abrir_estado(dialogo.resultado["job"]))
            self.ir_estabilizacion()

    def detener_trabajo(self):
        if self.trabajador:
            self.trabajador.cancelacion.set()
            self.estado.setText("Deteniendo las tareas activas…")

    def ir_exportar_video(self):
        if not self.resultado:
            QMessageBox.information(
                self,
                "Exportación",
                "Abre una prueba guardada o usa «Exportar un análisis terminado».",
            )
            return
        if self._analizando:
            self._despues_pausa = self.ir_exportar_video
            self.pausar_trabajo()
            return
        if not self.resultado.get("complete"):
            self.exportar_avance()
            return
        self.mostrar_exportar_video(self.resultado["job"])

    def abrir_analisis_para_video(self):
        ruta = QFileDialog.getExistingDirectory(
            self,
            "Carpeta del análisis terminado (o su carpeta contenedora)",
            self.salida.text(),
        )
        if ruta:
            self.mostrar_exportar_video(ruta)

    def mostrar_exportar_video(self, ruta):
        from .dialogo_exportar_video import DialogoExportarVideo

        if not self.salir_panel():
            return
        self.reproductor.pause()
        try:
            dialogo = DialogoExportarVideo(ruta, self)
        except Exception as e:
            self.mostrar_error(str(e))
            return
        dialogo.fusion.hide()
        dialogo.boton_fusion_completa.hide()
        self.integrar_panel(dialogo)

    def alternar_reproduccion(self):
        """Inicia o pausa el visor con los cuadros disponibles de la etapa actual."""
        ordinales = self.ordinales_reproduccion()
        if not ordinales:
            return
        if self.reproduccion_activa():
            self.pausar_reproduccion()
            return
        if self._analizando:
            self._seguir_avance = False
        if (
            not self._preparando
            and self.resultado.get("preview_available")
            and len(ordinales) == len(self.resultado["rows"])
        ):
            self._reloj_fotogramas.stop()
            if self.reproductor.playbackState() == QMediaPlayer.PlayingState:
                self.reproductor.pause()
                return
            video = QUrl.fromLocalFile(
                str((Path(self.trabajo_activo) / "comparison.mp4").resolve())
            )
            if self.reproductor.source() != video:
                self.reproductor.setSource(video)
            self.reproductor.setPlaybackRate(self.fps.value() / self.resultado["fps"])
            self.reproductor.setPosition(
                round(
                    self._indice_filas.get(self.ordinal_elegido, 0) * 1000 / self.resultado["fps"]
                )
            )
            self.visor.setCurrentIndex(1)
            self.reproductor.play()
            return
        # El visor aplica las decisiones vigentes de revisión y funciona sin un MP4.
        self.reproductor.pause()
        actual = (
            getattr(self, "_ordinal_previo", None) if self._preparando else self.ordinal_elegido
        )
        self.seleccionar_ordinal(
            actual if actual in ordinales else ordinales[0], reproduciendo=True
        )
        self._reloj_fotogramas.start(max(1, round(1000 / self.fps.value())))
        self.actualizar_reproduccion()

    def avanzar_previsualizacion(self):
        if self._preparando:
            if self._reloj_fuente.isActive() or (
                self._lector_fuente and self._lector_fuente.isRunning()
            ):
                return
            actual = getattr(self, "_ordinal_previo", self.indice_referencia.value())
        else:
            if self._lector_fotogramas and self._lector_fotogramas.isRunning():
                return
            actual = self.ordinal_elegido
        ordinales = self.ordinales_reproduccion()
        if not ordinales:
            self.pausar_reproduccion()
            return
        indice = bisect.bisect_right(ordinales, actual if actual is not None else -1) % len(
            ordinales
        )
        self.seleccionar_ordinal(ordinales[indice], reproduciendo=True)

    def buscar_fotograma(self, index):
        if self._preparando and self.secuencia:
            self.buscar_ordinal(index)
            return
        if self.resultado and self.resultado["rows"]:
            self.buscar_ordinal(
                self.resultado["rows"][max(0, min(index, len(self.resultado["rows"]) - 1))][
                    "ordinal"
                ]
            )

    def buscar_ordinal(self, ordinal):
        """Busca conservando pausa/reproducción y el medio de previsualización."""
        activa = self.reproduccion_activa()
        if self._analizando:
            self._seguir_avance = False
        ordinales = self.ordinales_reproduccion()
        if activa and ordinales and ordinal not in ordinales:
            indice = min(bisect.bisect_left(ordinales, ordinal), len(ordinales) - 1)
            ordinal = ordinales[indice]
        if activa and not ordinales:
            self.pausar_reproduccion()
            activa = False
        if (
            not self._preparando
            and self.resultado
            and self.resultado.get("preview_available")
            and len(ordinales) == len(self.resultado["rows"])
            and self.visor.currentIndex() == 1
            and ordinal in self._indice_filas
        ):
            indice = self._indice_filas[ordinal]
            self.ordinal_elegido = ordinal
            self.linea_tiempo.establecer_actual(ordinal)
            self.deslizador.setValue(indice)
            self.mostrar_estado_fotograma(self.resultado["rows"][indice])
            self.reproductor.setPosition(round(indice * 1000 / self.resultado["fps"]))
        else:
            era_video = self.visor.currentIndex() == 1
            if era_video:
                self.reproductor.pause()
            self.seleccionar_ordinal(ordinal, reproduciendo=activa)
            if activa and era_video and self._intencion_busqueda is None:
                self._reloj_fotogramas.start(max(1, round(1000 / self.fps.value())))
        self.actualizar_reproduccion()

    def actualizar_posicion(self, ms):
        """Sincroniza la navegación con los milisegundos del vídeo de comparación."""
        if self._intencion_busqueda is not None or self.visor.currentIndex() != 1:
            return
        if self.resultado and self.resultado["rows"]:
            i = min(
                len(self.resultado["rows"]) - 1,
                round(ms * self.resultado["fps"] / 1000),
            )
            r = self.resultado["rows"][i]
            self.ordinal_elegido = r["ordinal"]
            self.linea_tiempo.establecer_actual(r["ordinal"])
            if not self.deslizador.isSliderDown():
                self.deslizador.setValue(i)
            self.mostrar_estado_fotograma(
                r, f"{ms / 1000:.2f} s · Vídeo comparativo de previsualización."
            )

    def avanzar_fotogramas(self, d):
        """Avanza un número relativo de cuadros dentro de los límites de la vista actual."""
        self.pausar_reproduccion()
        if self._preparando and self.secuencia:
            self.seleccionar_ordinal(
                max(
                    0,
                    min(
                        len(self.secuencia["files"]) - 1,
                        getattr(self, "_ordinal_previo", self.indice_referencia.value()) + d,
                    ),
                )
            )
            return
        if self.resultado and self.resultado["rows"]:
            self._reloj_fotogramas.stop()
            filas = self.resultado["rows"]
            i = self._indice_filas.get(self.ordinal_elegido, 0)
            self.seleccionar_ordinal(filas[(i + d) % len(filas)]["ordinal"])

    def seleccionar_segmento(self, fila, col):
        if not self.resultado:
            return
        s = self.resultado["segments"][fila]
        parte = self.resultado["rows"][s["start_index"] : s["end_index_exclusive"]]
        target = (
            next((r for r in parte if revision.necesita_revision(r)), parte[0])
            if col == 2
            else parte[0]
        )
        self.seleccionar_ordinal(target["ordinal"])
        if col == 2 and self.boton_revisar.isEnabled():
            self.revisar_fotograma(scope_ordinals=[r["ordinal"] for r in parte])

    def siguiente_problema(self):
        if not self.resultado:
            return
        filas = self.resultado["rows"]
        if not filas:
            return
        actual = next((i for i, r in enumerate(filas) if r["ordinal"] == self.ordinal_elegido), 0)
        for d in range(1, len(filas) + 1):
            i = (actual + d) % len(filas)
            if revision.necesita_revision(filas[i]):
                self.seleccionar_ordinal(filas[i]["ordinal"])
                return
        self.estado.setText("No hay fotogramas señalados para revisión en esta muestra.")

    def closeEvent(self, e):
        """Detiene o espera los trabajadores antes de permitir que Qt destruya la ventana."""
        if self.actualizaciones.ocupado():
            self.actualizaciones.tarea.cancelar.set()
            self.statusBar().showMessage(
                "Terminando la operación de actualización. Cierra de nuevo al terminar."
            )
            e.ignore()
            return
        if not self.salir_panel():
            e.ignore()
            return
        if self.trabajador and self.trabajador.isRunning():
            self.detener_trabajo()
            e.ignore()
            self.estado.setText("Deteniendo el trabajo. Cierra de nuevo cuando termine.")
            return
        self.cancelar_lectura_fuente()
        if any(
            w and w.isRunning()
            for w in [
                self._consulta,
                self._lector_fotogramas,
                self._lector_fuente,
                getattr(self, "_trabajador_referencias", None),
            ]
        ):
            for w in [
                self._consulta,
                self._lector_fotogramas,
                self._lector_fuente,
                getattr(self, "_trabajador_referencias", None),
            ]:
                if w:
                    w.cancelacion.set()
            e.ignore()
            self.estado.setText("Terminando la lectura de los resultados…")
            return
        self.reloj_observacion.stop()
        self._reloj_fotogramas.stop()
        self.reproductor.stop()
        self.reproductor.setSource(QUrl())
        e.accept()


def main():
    """Crea la aplicación Qt, restaura las preferencias y abre la ventana principal."""
    from .herramientas_video import restaurar
    from .interfaz import aplicar_estilo

    aplicacion = QApplication(sys.argv)
    aplicar_estilo(aplicacion)
    restaurar()
    w = Ventana()
    w.show()
    w.actualizaciones.iniciar()
    if "--abrir-proyecto" in sys.argv:
        indice = sys.argv.index("--abrir-proyecto")
        if indice + 1 < len(sys.argv):
            QTimer.singleShot(0, lambda: w.abrir_proyecto(sys.argv[indice + 1]))
    sys.exit(aplicacion.exec())


if __name__ == "__main__":
    main()
