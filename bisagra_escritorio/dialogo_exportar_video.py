"""Editor de exportación: los ajustes se guardan separados de las medidas inmutables."""

import bisect
import copy
import threading
from fractions import Fraction
from pathlib import Path

import cv2
from PySide6.QtCore import QRect, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QImage, QPainter, QPen, QPixmap
from PySide6.QtMultimedia import QMediaPlayer
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QStackedWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from . import exportacion
from . import previsualizacion as display_preview
from .controles import Detalles, actualizar_transporte, propiedad_visual
from .interfaz import DeslizadorFotogramas
from .panel_salidas_video import PanelSalidasVideo


class Tarea(QThread):
    """Trabajador cancelable que devuelve progreso entero, resultado o mensaje de error."""

    progreso = Signal(int, str)
    terminada = Signal(object)
    fallida = Signal(str)

    def __init__(self, fn):
        super().__init__()
        self.funcion = fn
        self.cancelacion = threading.Event()

    def run(self):
        try:
            self.terminada.emit(self.funcion(self.progreso.emit, self.cancelacion))
        except Exception as e:
            self.fallida.emit(str(e))


class VisorRecorte(QLabel):
    """Visor que convierte gestos del puntero en recortes sobre píxeles originales."""

    recorte_elegido = Signal(object)
    recorte_cambiando = Signal(object)
    edicion_iniciada = Signal()

    def __init__(self):
        super().__init__()
        self.setMinimumSize(280, 220)
        self.setAlignment(Qt.AlignCenter)
        self.imagen_qt = None
        self.recorte = None
        self.dimensiones_imagen = None
        self.origen = None
        self.recuadro = QRect()
        self.drag = None
        self.recorte_inicial = None
        self.setMouseTracking(True)

    def establecer_imagen(self, pic, dimensiones, crop):
        self.imagen_qt = pic
        self.dimensiones_imagen = dimensiones
        self.recorte = crop
        self.update()

    def paintEvent(self, event):
        if self.imagen_qt is None:
            return super().paintEvent(event)
        p = QPainter(self)
        tamano = self.imagen_qt.size().scaled(self.size(), Qt.KeepAspectRatio)
        self.recuadro = QRect(
            (self.width() - tamano.width()) // 2,
            (self.height() - tamano.height()) // 2,
            tamano.width(),
            tamano.height(),
        )
        p.drawImage(self.recuadro, self.imagen_qt)
        if self.recorte:
            h, w = self.dimensiones_imagen
            x, y, cw, ch = self.recorte
            r = QRect(
                self.recuadro.x() + round(x / w * self.recuadro.width()),
                self.recuadro.y() + round(y / h * self.recuadro.height()),
                round(cw / w * self.recuadro.width()),
                round(ch / h * self.recuadro.height()),
            )
            p.setPen(QPen(Qt.green, 2))
            p.drawRect(r)
            p.setBrush(Qt.white)
            for hx, hy in self.tiradores().values():
                p.drawRect(QRect(round(hx) - 4, round(hy) - 4, 8, 8))

    def tiradores(self):
        """Devuelve posiciones de esquinas y bordes del recorte en coordenadas del widget."""
        if not self.recorte or not self.dimensiones_imagen or self.recuadro.isEmpty():
            return {}
        h, w = self.dimensiones_imagen
        x, y, cw, ch = self.recorte
        izquierda = self.recuadro.x() + x / w * self.recuadro.width()
        r = self.recuadro.x() + (x + cw) / w * self.recuadro.width()
        t = self.recuadro.y() + y / h * self.recuadro.height()
        b = self.recuadro.y() + (y + ch) / h * self.recuadro.height()
        return {
            "lt": (izquierda, t),
            "rt": (r, t),
            "lb": (izquierda, b),
            "rb": (r, b),
            "l": (izquierda, (t + b) / 2),
            "r": (r, (t + b) / 2),
            "t": ((izquierda + r) / 2, t),
            "b": ((izquierda + r) / 2, b),
        }

    def objetivo(self, pos):
        """Identifica el tirador, borde o interior arrastrable bajo el puntero."""
        handles = self.tiradores()
        for nombre, (x, y) in handles.items():
            if abs(pos.x() - x) <= 9 and abs(pos.y() - y) <= 9:
                return nombre
        # Los bordes se arrastran en toda su longitud y también desde sus tiradores.
        if handles:
            izquierda, t = handles["lt"]
            r, b = handles["rb"]
            if t <= pos.y() <= b:
                if abs(pos.x() - izquierda) <= 9:
                    return "l"
                if abs(pos.x() - r) <= 9:
                    return "r"
            if izquierda <= pos.x() <= r:
                if abs(pos.y() - t) <= 9:
                    return "t"
                if abs(pos.y() - b) <= 9:
                    return "b"
            if izquierda < pos.x() < r and t < pos.y() < b:
                return "move"
        return "new"

    def cursor_para(self, mode):
        return {
            "lt": Qt.SizeFDiagCursor,
            "rb": Qt.SizeFDiagCursor,
            "rt": Qt.SizeBDiagCursor,
            "lb": Qt.SizeBDiagCursor,
            "l": Qt.SizeHorCursor,
            "r": Qt.SizeHorCursor,
            "t": Qt.SizeVerCursor,
            "b": Qt.SizeVerCursor,
            "move": Qt.SizeAllCursor,
        }.get(mode, Qt.CrossCursor)

    def punto_imagen(self, event):
        """Convierte el evento de ratón a un punto limitado al tamaño original de la imagen."""
        if not self.dimensiones_imagen or self.recuadro.isEmpty():
            return None
        h, w = self.dimensiones_imagen
        return (
            max(
                0,
                min(
                    w, round((event.position().x() - self.recuadro.x()) / self.recuadro.width() * w)
                ),
            ),
            max(
                0,
                min(
                    h,
                    round((event.position().y() - self.recuadro.y()) / self.recuadro.height() * h),
                ),
            ),
        )

    def mousePressEvent(self, event):
        if (
            event.button() == Qt.LeftButton
            and self.imagen_qt is not None
            and self.recuadro.contains(event.position().toPoint())
        ):
            self.edicion_iniciada.emit()
            self.origen = self.punto_imagen(event)
            self.drag = self.objetivo(event.position())
            self.recorte_inicial = list(self.recorte) if self.recorte else None
            self.setCursor(self.cursor_para(self.drag))

    def calcular_recorte(self, end):
        """Calcula el recorte tras dibujar, mover o arrastrar un límite, sin invertir sus ejes."""
        h, w = self.dimensiones_imagen
        ox, oy = self.origen
        ex, ey = end
        if self.drag == "new":
            izquierda, r = sorted((ox, ex))
            t, b = sorted((oy, ey))
            return (
                [izquierda, t, max(1, r - izquierda), max(1, b - t)]
                if izquierda < w and t < h
                else None
            )
        x, y, cw, ch = self.recorte_inicial
        izquierda, r = x, x + cw
        t, b = y, y + ch
        dx, dy = ex - ox, ey - oy
        if self.drag == "move":
            return [max(0, min(w - cw, x + dx)), max(0, min(h - ch, y + dy)), cw, ch]
        if "l" in self.drag:
            izquierda = max(0, min(r - 1, x + dx))
        if "r" in self.drag:
            r = max(izquierda + 1, min(w, x + cw + dx))
        if "t" in self.drag:
            t = max(0, min(b - 1, y + dy))
        if "b" in self.drag:
            b = max(t + 1, min(h, y + ch + dy))
        return [izquierda, t, r - izquierda, b - t]

    def mouseMoveEvent(self, event):
        if self.origen is not None and self.drag:
            crop = self.calcular_recorte(self.punto_imagen(event))
            if crop:
                self.recorte = crop
                self.recorte_cambiando.emit(list(crop))
                self.update()
        else:
            self.setCursor(self.cursor_para(self.objetivo(event.position())))

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.origen is not None:
            crop = self.calcular_recorte(self.punto_imagen(event))
            if crop:
                self.recorte = crop
                self.recorte_elegido.emit(list(crop))
                self.update()
        self.origen = None
        self.drag = None
        self.recorte_inicial = None


def imagen_qt(pic):
    """Copia una imagen de OpenCV a QImage con el orden de canales adecuado."""
    rgb = cv2.cvtColor(pic, cv2.COLOR_BGR2RGB)
    return QImage(rgb.data, rgb.shape[1], rgb.shape[0], rgb.strides[0], QImage.Format_RGB888).copy()


class DialogoExportarVideo(QDialog):
    """Editor de encuadre y entrega que conserva intactas las medidas del análisis."""

    def __init__(self, trabajo, parent=None):
        super().__init__(parent)
        self.setWindowTitle("bisagra · Exportar video")
        self.resize(1180, 850)
        self.trabajo = trabajo
        self.run, self.especificacion, self.filas = exportacion.cargar_analisis(trabajo)
        self.ajustes = exportacion.cargar_ajustes(trabajo)
        self._carpeta_salida = Path(trabajo)
        self.dimensiones_imagen = self.especificacion["calibration"]["reference_meta"][
            "original_shape"
        ]
        self.tarea = None
        self.controles = []
        self.imagen_salida = None
        self._lector_vista = None
        self._revision_vista = 0
        self._vista_pendiente = False
        self._ajustes_video = None
        self._indices_video = []
        self._rango_video = None
        self._intencion_busqueda = None
        self._buscar_al_soltar = False
        self._continuar_preparacion = False
        self._preparando_movimiento = False
        self.reproductor = QMediaPlayer(self)
        self.reproductor.setLoops(QMediaPlayer.Infinite)
        contenido = QWidget()
        disposicion = QVBoxLayout(contenido)
        disposicion.addWidget(
            Detalles(
                "Ayuda de encuadre",
                "Arrastra los bordes o esquinas para recortar y el interior para mover el recorte. Magenta = zona sin imagen. La previsualización es orientativa; el vídeo se revela desde los originales.",
            )
        )
        if self.especificacion.get("snapshot"):
            copia = self.especificacion["snapshot"]
            etiqueta = QLabel(
                f"Avance congelado: {copia['first_file']} → {copia['last_file']} · {len(self.filas):,} medidos de {copia['parent_selected']:,} del trabajo original."
            )
            etiqueta.setWordWrap(True)
            disposicion.addWidget(etiqueta)
        cuerpo = QHBoxLayout()
        disposicion.addLayout(cuerpo, 1)
        panel = QWidget()
        formulario = QFormLayout(panel)
        formulario.setRowWrapPolicy(QFormLayout.WrapAllRows)
        desplazamiento = QScrollArea()
        desplazamiento.setWidgetResizable(True)
        desplazamiento.setWidget(panel)
        self.pestanas_ajustes = QTabWidget()
        self.pestanas_ajustes.setMinimumWidth(270)
        self.pestanas_ajustes.setMaximumWidth(380)
        self.pestanas_ajustes.addTab(desplazamiento, "Encuadre")
        cuerpo.addWidget(self.pestanas_ajustes)
        incluidos = sum(r.get("review_decision", {}).get("action") != "exclude" for r in self.filas)
        self.opciones_salida = PanelSalidasVideo(self.ajustes, incluidos)
        desplazamiento_salida = QScrollArea()
        desplazamiento_salida.setWidgetResizable(True)
        desplazamiento_salida.setWidget(self.opciones_salida)
        self.pestanas_ajustes.addTab(desplazamiento_salida, "Archivos · formatos y calidad")
        self.fps = QLineEdit(self.ajustes["fps"])
        self.fps.setPlaceholderText("18 o 24000/1001")
        formulario.addRow("Cadencia del vídeo (fps)", self.fps)
        self.angulo = QDoubleSpinBox()
        self.angulo.setRange(-180, 180)
        self.angulo.setDecimals(3)
        self.angulo.setSingleStep(0.1)
        self.angulo.setSuffix(" °")
        self.angulo.setValue(self.ajustes["rotation"])
        self.angulo.setToolTip(
            "Rotación adicional de la imagen. Positivo = antihorario; se conserva al exportar."
        )
        self.recorte = []
        h, w = self.dimensiones_imagen
        for etiqueta, limite, value in zip(
            ["Izquierda px", "Arriba px", "Ancho px", "Alto px"],
            [w - 1, h - 1, w, h],
            self.ajustes["crop"],
        ):
            selector = QSpinBox()
            selector.setRange(1 if len(self.recorte) > 1 else 0, limite)
            selector.setValue(value)
            self.recorte.append(selector)
            formulario.addRow(etiqueta, selector)
        self.margen_derecho = QSpinBox()
        self.margen_inferior = QSpinBox()
        for etiqueta, widget, clave in [
            ("Añadir margen negro a la derecha (px)", self.margen_derecho, "pad_right"),
            ("Añadir margen negro abajo (px)", self.margen_inferior, "pad_bottom"),
        ]:
            widget.setRange(0, 8192)
            widget.setValue(self.ajustes[clave])
            formulario.addRow(etiqueta, widget)
            widget.setToolTip(
                "Añade espacio negro después del recorte; en esta vista se señala en magenta. Usa 0 para no añadir margen."
            )
        self.boton_quitar_margenes = QPushButton("Quitar márgenes añadidos")
        self.boton_quitar_margenes.clicked.connect(self.quitar_margenes)
        formulario.addRow(self.boton_quitar_margenes)
        self.politica = QComboBox()
        self.politica.addItem("Detener si falta corrección válida", "stop")
        self.politica.addItem("Conservar sin estabilizar (explícito)", "uncorrected")
        self.politica.setCurrentIndex(self.politica.findData(self.ajustes["rejected"]))
        formulario.addRow("Fotogramas rechazados", self.politica)
        self.fotograma = QSpinBox()
        self.fotograma.setRange(0, len(self.filas) - 1)
        formulario.addRow("Vista: índice de salida", self.fotograma)
        self.dimensiones = QLabel()
        self.dimensiones.setWordWrap(True)
        formulario.addRow(self.dimensiones)
        restablecer = QPushButton("Restaurar lienzo completo")
        restablecer.clicked.connect(lambda: self.establecer_recorte([0, 0, w, h]))
        formulario.addRow(restablecer)
        self.previsualizacion = QPushButton("Actualizar previsualización")
        self.previsualizacion.clicked.connect(self.previsualizar_fotograma)
        self.boton_guardar = QPushButton("Guardar ajustes")
        self.boton_guardar.clicked.connect(self.guardar_ajustes)
        self.boton_validar = QPushButton("Comprobar compatibilidad")
        self.boton_validar.clicked.connect(self.validar_salida)
        self.boton_exportar = QPushButton("Exportar formatos seleccionados…")
        propiedad_visual(self.boton_exportar, "principal", True)
        self.boton_exportar.clicked.connect(self.exportar_salida)
        self.fusion = QPushButton("Guardar prueba Fusion · 3 cuadros…")
        self.fusion.clicked.connect(self.prueba_fusion)
        self.boton_fusion_completa = QPushButton("Exportar análisis completo a Fusion…")
        self.boton_fusion_completa.clicked.connect(self.fusion_completa)
        self.cancelacion = QPushButton("Cancelar operación")
        self.cancelacion.setEnabled(False)
        self.cancelacion.clicked.connect(self.cancelar_trabajo)
        vista_panel = QWidget()
        vista_disposicion = QVBoxLayout(vista_panel)
        vista_disposicion.setContentsMargins(0, 0, 0, 0)
        cuerpo.addWidget(vista_panel, 1)
        giro = QHBoxLayout()
        vista_disposicion.addLayout(giro)
        giro.addWidget(QLabel("Girar imagen"))
        self.girar_izquierda = QPushButton("90° izquierda")
        self.girar_derecha = QPushButton("90° derecha")
        self.restablecer_giro = QPushButton("Restablecer 0°")
        self.girar_izquierda.setToolTip("Girar 90 grados en sentido antihorario")
        self.girar_derecha.setToolTip("Girar 90 grados en sentido horario")
        self.girar_izquierda.clicked.connect(lambda: self.girar(90))
        self.girar_derecha.clicked.connect(lambda: self.girar(-90))
        self.restablecer_giro.clicked.connect(lambda: self.angulo.setValue(0))
        for boton in (self.girar_izquierda, self.girar_derecha):
            giro.addWidget(boton)
        giro.addWidget(self.angulo)
        giro.addWidget(self.restablecer_giro)
        self.deslizador_angulo = QSlider(Qt.Horizontal)
        self.deslizador_angulo.setRange(-18000, 18000)
        self.deslizador_angulo.setValue(round(self.angulo.value() * 100))
        self.deslizador_angulo.setToolTip(
            "Arrastra para girar; usa el valor en grados para un ajuste preciso."
        )
        vista_disposicion.addWidget(self.deslizador_angulo)
        self.deslizador_angulo.valueChanged.connect(lambda value: self.angulo.setValue(value / 100))
        self.deslizador_angulo.sliderReleased.connect(lambda: self.reloj.start())
        self.angulo.valueChanged.connect(self.sincronizar_deslizador_angulo)
        reflejos = QHBoxLayout()
        vista_disposicion.addLayout(reflejos)
        self.reflejar_horizontal = QCheckBox("Invertir horizontal")
        self.reflejar_vertical = QCheckBox("Invertir vertical")
        for control, clave in [
            (self.reflejar_horizontal, "flip_horizontal"),
            (self.reflejar_vertical, "flip_vertical"),
        ]:
            control.setChecked(self.ajustes.get(clave, False))
            control.setToolTip(
                "Invierte la imagen en el lienzo y en el vídeo exportado. Ajusta el recorte sobre la vista invertida."
            )
            reflejos.addWidget(control)
        self.pestanas = QTabWidget()
        vista_disposicion.addWidget(self.pestanas, 1)
        self.lienzo = VisorRecorte()
        self.lienzo.recorte_elegido.connect(self.establecer_recorte)
        self.lienzo.recorte_cambiando.connect(self.arrastrar_recorte)
        self.pestanas.addTab(self.lienzo, "Lienzo")
        self.lienzo.edicion_iniciada.connect(
            lambda: (self.detener_reproduccion(), self.reloj.stop())
        )
        self.salida = QLabel()
        self.salida.setAlignment(Qt.AlignCenter)
        self.salida.setMinimumSize(280, 220)
        self.salida.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        self.visor_salida = QStackedWidget()
        self.visor_salida.addWidget(self.salida)
        self.video = QVideoWidget()
        self.reproductor.setVideoOutput(self.video)
        self.visor_salida.addWidget(self.video)
        self.pestanas.addTab(self.visor_salida, "Salida final")
        reproduccion = QHBoxLayout()
        vista_disposicion.addLayout(reproduccion)
        self.reproducir_movimiento = QPushButton()
        actualizar_transporte(self.reproducir_movimiento, False)
        self.reproducir_movimiento.clicked.connect(self.alternar_movimiento)
        reproduccion.addWidget(self.reproducir_movimiento)
        self.rango_movimiento = QComboBox()
        self.rango_movimiento.setAccessibleName("Tramo de previsualización")
        self.rango_movimiento.addItem("10 segundos desde este cuadro", 10)
        self.rango_movimiento.addItem("30 segundos desde este cuadro", 30)
        self.rango_movimiento.addItem("Secuencia completa", None)
        reproduccion.addWidget(self.rango_movimiento)
        self.preparar_movimiento = QPushButton("Preparar previsualización")
        self.preparar_movimiento.clicked.connect(lambda: self.preparar_reproduccion())
        reproduccion.addWidget(self.preparar_movimiento)
        self.rango_movimiento.setToolTip(
            "Solo limita la previsualización de trabajo. La muestra de exportación se elige en Archivos de salida y utiliza los originales."
        )
        self.reproductor.playbackStateChanged.connect(self.actualizar_transporte)
        self.rango_movimiento.currentIndexChanged.connect(lambda index: self.detener_reproduccion())
        self.deslizador_movimiento = DeslizadorFotogramas(Qt.Horizontal)
        self.deslizador_movimiento.setRange(0, len(self.filas) - 1)
        self.deslizador_movimiento.sliderMoved.connect(self.buscar_movimiento)
        self.deslizador_movimiento.sliderPressed.connect(self.iniciar_busqueda)
        self.deslizador_movimiento.sliderReleased.connect(self.terminar_busqueda)
        self.deslizador_movimiento.setAccessibleName("Posición en la previsualización de salida")
        vista_disposicion.addWidget(self.deslizador_movimiento)
        self.tiempo_movimiento = QLabel("Previsualización sin preparar")
        propiedad_visual(self.tiempo_movimiento, "tono", "neutro")
        self.tiempo_movimiento.setToolTip(
            "Para evaluar la compresión final, activa Exportar una muestra en las opciones de salida."
        )
        self.tiempo_movimiento.setWordWrap(True)
        vista_disposicion.addWidget(self.tiempo_movimiento)
        self.pestanas.currentChanged.connect(
            lambda index: self.detener_reproduccion() if index == 0 else None
        )
        self.reproductor.positionChanged.connect(self.posicion_movimiento)
        self.reproductor.errorOccurred.connect(
            lambda error, message: self.estado.setText("No se pudo reproducir la vista: " + message)
        )
        pie = QVBoxLayout()
        for botones in [
            (self.previsualizacion, self.boton_guardar, self.boton_validar),
            (self.boton_exportar, self.fusion, self.cancelacion),
        ]:
            acciones = QHBoxLayout()
            pie.addLayout(acciones)
            for boton in botones:
                acciones.addWidget(boton)
        pie.addWidget(self.boton_fusion_completa)
        self.estado = QLabel("")
        self.estado.setWordWrap(True)
        pie.addWidget(self.estado)
        self.progreso = QProgressBar()
        pie.addWidget(self.progreso)
        zona = QScrollArea()
        zona.setWidgetResizable(True)
        zona.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        zona.setWidget(contenido)
        general = QVBoxLayout(self)
        general.setContentsMargins(0, 0, 0, 0)
        general.addWidget(zona, 1)
        general.addLayout(pie)
        self.controles = [
            self.pestanas_ajustes,
            self.opciones_salida,
            self.fps,
            self.angulo,
            self.deslizador_angulo,
            self.girar_izquierda,
            self.girar_derecha,
            self.restablecer_giro,
            self.reflejar_horizontal,
            self.reflejar_vertical,
            *self.recorte,
            self.margen_derecho,
            self.margen_inferior,
            self.boton_quitar_margenes,
            self.politica,
            self.fotograma,
            restablecer,
            self.previsualizacion,
            self.boton_guardar,
            self.boton_validar,
            self.boton_exportar,
            self.fusion,
            self.boton_fusion_completa,
            self.lienzo,
            self.reproducir_movimiento,
            self.rango_movimiento,
            self.preparar_movimiento,
            self.deslizador_movimiento,
        ]
        self.reloj = QTimer(self)
        self.reloj.setSingleShot(True)
        self.reloj.setInterval(16)
        self.reloj.timeout.connect(self.previsualizar_fotograma)
        for widget in [self.angulo, *self.recorte, self.margen_derecho, self.margen_inferior]:
            widget.valueChanged.connect(self.cambiar_ajustes)
        self.fotograma.valueChanged.connect(self.cambiar_fotograma)
        self.politica.currentIndexChanged.connect(self.cambiar_ajustes)
        self.reflejar_horizontal.toggled.connect(self.cambiar_ajustes)
        self.reflejar_vertical.toggled.connect(self.cambiar_ajustes)
        self.fps.textChanged.connect(self.cambiar_ajustes)
        self.opciones_salida.cambiadas.connect(self.cambiar_ajustes)
        self.actualizar_dimensiones()
        self.progreso.hide()
        self.cancelacion.hide()
        QTimer.singleShot(0, self.previsualizar_fotograma)

    def valores(self):
        """Recoge los ajustes de entrega en el contrato JSON asociado al análisis."""
        return {
            **self.ajustes,
            "rotation": self.angulo.value(),
            "flip_horizontal": self.reflejar_horizontal.isChecked(),
            "flip_vertical": self.reflejar_vertical.isChecked(),
            "crop": [s.value() for s in self.recorte],
            "pad_right": self.margen_derecho.value(),
            "pad_bottom": self.margen_inferior.value(),
            "fps": self.fps.text().strip(),
            **self.opciones_salida.valores(self.fps.text().strip()),
            "rejected": self.politica.currentData(),
        }

    def actualizar_dimensiones(self):
        try:
            w, h, fps = exportacion.validar_ajustes(self.valores(), self.dimensiones_imagen)
            from .revision import filas_entrega

            incluidos = len(filas_entrega(self.filas))
            excluidos = len(self.filas) - incluidos
            self.dimensiones.setText(
                f"Salida: {w} × {h} · {fps} fps\n{incluidos} fotogramas · {incluidos / float(fps):.3f} s"
                + (f" · {excluidos} excluidos: el vídeo se acorta" if excluidos else "")
            )
            planes = exportacion.plan_exportacion(
                self.trabajo,
                self.valores(),
                self._carpeta_salida,
                self.opciones_salida.nombre.text().strip(),
            )
            lineas = ["Plan de exportación · " + str(self._carpeta_salida)]
            for plan in planes:
                codificacion = plan["codificacion"]
                detalle = ""
                if codificacion:
                    parametro = "cq" if plan["preset"] == "h264_nvenc" else "crf"
                    detalle = f" · {parametro.upper()} {codificacion[parametro]} · {codificacion['velocidad']}"
                lineas.append(
                    f"{plan['nombre']}\n{plan['width']} × {plan['height']} · {plan['fps']} fps · {plan['frames']} cuadros · {float(Fraction(plan['duration'])):.3f} s\n{plan['pix_fmt']} · BT.709 limitado{detalle}"
                )
            lineas.append("Mismos originales y encuadre para todas las salidas. Sin audio.")
            self.opciones_salida.plan.setText("\n\n".join(lineas))
            if self.margen_derecho.value() or self.margen_inferior.value():
                self.dimensiones.setText(
                    self.dimensiones.text()
                    + f"\nMargen añadido: {self.margen_derecho.value()} px a la derecha, {self.margen_inferior.value()} px abajo (magenta en la vista)."
                )
        except ValueError as e:
            self.dimensiones.setText(str(e))
            self.opciones_salida.plan.setText(str(e))

    def sincronizar_deslizador_angulo(self, value):
        self.deslizador_angulo.blockSignals(True)
        self.deslizador_angulo.setValue(round(value * 100))
        self.deslizador_angulo.blockSignals(False)

    def girar(self, degrees):
        self.angulo.setValue((self.angulo.value() + degrees + 180) % 360 - 180)

    def cambiar_ajustes(self, *args):
        """Invalida la reproducción del encuadre anterior y programa una vista actualizada."""
        self.detener_reproduccion()
        self.visor_salida.setCurrentIndex(0)
        if self._ajustes_video is not None and self.valores() != self._ajustes_video:
            self.tiempo_movimiento.setText(
                "Previsualización desactualizada · Reproducir prepara los ajustes actuales"
            )
            propiedad_visual(self.tiempo_movimiento, "tono", "aviso")
        self._revision_vista += 1
        self.actualizar_dimensiones()
        self.lienzo.recorte = [s.value() for s in self.recorte]
        self.lienzo.update()
        self.reloj.start()

    def cambiar_fotograma(self, index):
        self.detener_reproduccion()
        self.visor_salida.setCurrentIndex(0)
        self.deslizador_movimiento.setValue(index)
        self._revision_vista += 1
        self.reloj.start()

    def detener_reproduccion(self):
        self._intencion_busqueda = None
        self._buscar_al_soltar = False
        self._continuar_preparacion = False
        self.reproductor.pause()
        self.actualizar_transporte()

    def actualizar_transporte(self, *args):
        actualizar_transporte(
            self.reproducir_movimiento,
            bool(self._intencion_busqueda)
            or self._continuar_preparacion
            or self.reproductor.playbackState() == QMediaPlayer.PlayingState,
        )

    def iniciar_busqueda(self):
        self._buscar_al_soltar = False
        self._intencion_busqueda = self.reproductor.playbackState() == QMediaPlayer.PlayingState
        self.reproductor.pause()

    def terminar_busqueda(self):
        continuar = self._intencion_busqueda
        preparar = self._buscar_al_soltar
        self._buscar_al_soltar = False
        self._intencion_busqueda = None
        if continuar:
            if preparar:
                self.preparar_reproduccion()
            elif self.visor_salida.currentIndex() == 1:
                self.reproductor.play()
        self.actualizar_transporte()

    def alternar_movimiento(self):
        if (
            self._continuar_preparacion
            or self._intencion_busqueda
            or self.reproductor.playbackState() == QMediaPlayer.PlayingState
        ):
            self.detener_reproduccion()
            return
        if (
            self._ajustes_video != self.valores()
            or self._rango_video != self.rango_movimiento.currentData()
            or self.fotograma.value() not in self._indices_video
        ):
            self.preparar_reproduccion()
            return
        self.pestanas.setCurrentIndex(1)
        self.visor_salida.setCurrentIndex(1)
        self.reproductor.setPosition(
            round(
                self._indices_video.index(self.fotograma.value())
                * 1000
                / float(Fraction(self._ajustes_video["fps"]))
            )
        )
        self.reproductor.play()

    def preparar_reproduccion(self, continuar=True):
        """Genera una copia de visor con los ajustes actuales y descarta resultados que ya cambiaron."""
        if self.tarea and self.tarea.isRunning():
            return
        try:
            ajustes = copy.deepcopy(self.valores())
            fps = exportacion.validar_ajustes(ajustes, self.dimensiones_imagen)[2]
            indices = [
                i
                for i, r in enumerate(self.filas)
                if r.get("review_decision", {}).get("action") != "exclude"
            ]
            segundos = self.rango_movimiento.currentData()
            if segundos is not None:
                indices = [i for i in indices if i >= self.fotograma.value()][
                    : max(1, round(segundos * float(fps)))
                ]
            if not indices:
                raise ValueError("No hay fotogramas incluidos desde el cuadro elegido.")
        except ValueError as error:
            self.estado.setText(str(error))
            return
        self.detener_reproduccion()
        self.reproductor.setSource(QUrl())
        self.visor_salida.setCurrentIndex(0)
        filas = [self.filas[i] for i in indices]
        raiz = self.especificacion["source_root"]
        dimensiones = self.dimensiones_imagen
        trabajo = self.trabajo

        def ready(result):
            if ajustes != self.valores() or segundos != self.rango_movimiento.currentData():
                self.tiempo_movimiento.setText(
                    "Previsualización desactualizada · prepara los ajustes actuales"
                )
                propiedad_visual(self.tiempo_movimiento, "tono", "aviso")
                return
            self._ajustes_video = ajustes
            self._indices_video = indices
            self._rango_video = segundos
            self.reproductor.setSource(QUrl.fromLocalFile(result["path"]))
            self.pestanas.setCurrentIndex(1)
            self.visor_salida.setCurrentIndex(1)
            self.tiempo_movimiento.setText(
                f"Previsualización vigente · {result['frames']} fotogramas · {result['fps']} fps"
            )
            propiedad_visual(self.tiempo_movimiento, "tono", "listo")
            if self._continuar_preparacion:
                self.reproductor.play()
            self._continuar_preparacion = False
            self.actualizar_transporte()

        self.iniciar_tarea(
            lambda progreso, control: display_preview.preparar_movimiento(
                trabajo, raiz, filas, dimensiones, ajustes, progreso, control
            ),
            ready,
        )
        self._preparando_movimiento = True
        self._continuar_preparacion = bool(continuar)
        self.tiempo_movimiento.setText("Preparando previsualización…")
        propiedad_visual(self.tiempo_movimiento, "tono", "neutro")
        self.reproducir_movimiento.setEnabled(True)
        self.actualizar_transporte()

    def posicion_movimiento(self, milliseconds):
        if (
            self.visor_salida.currentIndex() != 1
            or not self._indices_video
            or self._ajustes_video is None
            or self._intencion_busqueda is not None
        ):
            return
        i = min(
            len(self._indices_video) - 1,
            round(milliseconds * float(Fraction(self._ajustes_video["fps"])) / 1000),
        )
        index = self._indices_video[i]
        self.fotograma.blockSignals(True)
        self.fotograma.setValue(index)
        self.fotograma.blockSignals(False)
        if not self.deslizador_movimiento.isSliderDown():
            self.deslizador_movimiento.setValue(index)

    def buscar_movimiento(self, index):
        activa = (
            bool(self._intencion_busqueda)
            or self.reproductor.playbackState() == QMediaPlayer.PlayingState
        )
        self._buscar_al_soltar = False
        if activa and self.filas[index].get("review_decision", {}).get("action") == "exclude":
            incluidos = [
                i
                for i, r in enumerate(self.filas)
                if r.get("review_decision", {}).get("action") != "exclude"
            ]
            if incluidos:
                index = incluidos[min(bisect.bisect_left(incluidos, index), len(incluidos) - 1)]
        if self._ajustes_video == self.valores() and index in self._indices_video:
            self.pestanas.setCurrentIndex(1)
            self.visor_salida.setCurrentIndex(1)
            self.fotograma.blockSignals(True)
            self.fotograma.setValue(index)
            self.fotograma.blockSignals(False)
            self.reproductor.setPosition(
                round(
                    self._indices_video.index(index)
                    * 1000
                    / float(Fraction(self._ajustes_video["fps"]))
                )
            )
        else:
            self.detener_reproduccion()
            self.fotograma.setValue(index)
            self.tiempo_movimiento.setText(
                "Fuera del tramo preparado · Reproducir prepara desde este cuadro"
            )
            propiedad_visual(self.tiempo_movimiento, "tono", "neutro")
            if self.deslizador_movimiento.isSliderDown():
                self._intencion_busqueda = activa
                self._buscar_al_soltar = True
            elif activa:
                self.preparar_reproduccion()
        self.actualizar_transporte()

    def arrastrar_recorte(self, crop):
        for widget, value in zip(self.recorte, crop):
            widget.blockSignals(True)
            widget.setValue(value)
            widget.blockSignals(False)
        self.cambiar_ajustes()
        self.actualizar_dimensiones()

    def establecer_recorte(self, crop):
        for widget, value in zip(self.recorte, crop):
            widget.blockSignals(True)
            widget.setValue(value)
            widget.blockSignals(False)
        self.cambiar_ajustes()

    def quitar_margenes(self):
        for widget in (self.margen_derecho, self.margen_inferior):
            widget.blockSignals(True)
            widget.setValue(0)
            widget.blockSignals(False)
        self.cambiar_ajustes()

    def marcar_ocupado(self, ocupado):
        for widget in self.controles:
            widget.setEnabled(not ocupado)
        self.cancelacion.setEnabled(ocupado)
        self.cancelacion.setVisible(ocupado)
        self.progreso.setVisible(ocupado)
        if not ocupado:
            if (
                self._preparando_movimiento
                and self.tiempo_movimiento.text() == "Preparando previsualización…"
            ):
                self.tiempo_movimiento.setText("Previsualización interrumpida · vuelve a preparar")
                propiedad_visual(self.tiempo_movimiento, "tono", "aviso")
            self._preparando_movimiento = False
            self._continuar_preparacion = False
            self.actualizar_transporte()

    def iniciar_tarea(self, fn, success):
        """Ejecuta una operación de entrega y conecta su resultado al receptor indicado."""
        if self.tarea and self.tarea.isRunning():
            return
        self.detener_reproduccion()
        self.reloj.stop()
        self.marcar_ocupado(True)
        self.progreso.setValue(0)
        self.tarea = Tarea(fn)
        self.tarea.progreso.connect(self.informe)
        self.tarea.terminada.connect(success)
        self.tarea.fallida.connect(self.mostrar_error)
        self.tarea.finished.connect(lambda: self.marcar_ocupado(False))
        self.tarea.start()

    def informe(self, n, text):
        self.progreso.setValue(n)
        self.estado.setText(text)

    def mostrar_error(self, text):
        self.estado.setText(text)
        if not isinstance(text, str) or "cancelada" not in text:
            QMessageBox.warning(self, "No se pudo completar", text)

    def previsualizar_fotograma(self):
        """Solicita una vista de encuadre sin bloquear los controles ni aceptar lecturas antiguas."""
        if self.tarea and self.tarea.isRunning():
            return
        if self._lector_vista and self._lector_vista.isRunning():
            self._vista_pendiente = True
            return
        s = copy.deepcopy(self.valores())
        fila = self.filas[self.fotograma.value()]
        dimensiones = self.dimensiones_imagen
        raiz = self.especificacion["source_root"]
        revision = self._revision_vista
        self._vista_pendiente = False

        def work(progreso, control):
            exportacion.validar_ajustes(s, dimensiones)
            exportacion.comprobar_cancelacion(control)
            pic = display_preview.color(raiz, fila, dimensiones)
            completo = {
                **s,
                "crop": [0, 0, dimensiones[1], dimensiones[0]],
                "pad_right": 0,
                "pad_bottom": 0,
            }
            lienzo, _ = display_preview.representacion(pic, fila, dimensiones, completo)
            exportacion.comprobar_cancelacion(control)
            salida, vacio = display_preview.representacion(pic, fila, dimensiones, s)
            return lienzo, salida, vacio, s, fila

        self._lector_vista = Tarea(work)
        self._lector_vista.terminada.connect(
            lambda result: (
                self.mostrar_previsualizacion(result) if revision == self._revision_vista else None
            )
        )
        self._lector_vista.fallida.connect(
            lambda text: self.estado.setText(text) if revision == self._revision_vista else None
        )
        self._lector_vista.finished.connect(
            lambda: (
                self.reloj.start()
                if self._vista_pendiente or revision != self._revision_vista
                else None
            )
        )
        self._lector_vista.start()

    def mostrar_previsualizacion(self, result):
        lienzo, salida, vacio, s, fila = result
        self.lienzo.establecer_imagen(imagen_qt(lienzo), self.dimensiones_imagen, s["crop"])
        self.imagen_salida = imagen_qt(salida)
        self.ajustar_salida()
        self.estado.setText(
            f"{fila['source']['name']} · {vacio:.1%} sin imagen (máscara aproximada en esta vista) · "
            + (
                "estabilizado"
                if fila["status"] == "accepted"
                and fila.get("matrix_source_to_reference_original") is not None
                else "SIN ESTABILIZAR por elección explícita"
            )
        )

    def ajustar_salida(self):
        if self.imagen_salida:
            self.salida.setPixmap(
                QPixmap.fromImage(self.imagen_salida).scaled(
                    self.salida.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation
                )
            )

    def resizeEvent(self, event):
        super().resizeEvent(event)
        QTimer.singleShot(0, self.ajustar_salida)

    def guardar_ajustes(self):
        """Persiste el encuadre y las opciones actuales sin modificar las medidas."""
        try:
            exportacion.guardar_ajustes(self.trabajo, self.valores())
            self.estado.setText("Encuadre y opciones de exportación guardados para este proyecto.")
        except Exception as e:
            self.mostrar_error(str(e))

    def validar_salida(self):
        """Comprueba fuentes, encuadre y codificador antes de generar la entrega."""
        s = copy.deepcopy(self.valores())
        self.iniciar_tarea(
            lambda p, c: exportacion.comprobar_lote(self.trabajo, s, p, c),
            lambda r: self.informe(
                100,
                f"{len(r)} salida(s) compatibles: " + ", ".join(salida["encoder"] for salida in r),
            ),
        )

    def exportar_salida(self):
        """Solicita destino y genera una salida verificada con los ajustes actuales."""
        from . import herramientas_video

        if not herramientas_video.disponibles():
            if not herramientas_video.configurar(self):
                return
        s = copy.deepcopy(self.valores())
        try:
            exportacion.plan_exportacion(self.trabajo, s, nombre=s["nombre_salida"])
        except ValueError as error:
            self.mostrar_error(str(error))
            return
        ruta = QFileDialog.getExistingDirectory(
            self, "Carpeta para los formatos seleccionados", str(self._carpeta_salida)
        )
        if ruta:
            self._carpeta_salida = Path(ruta)
            self.actualizar_dimensiones()
            self.iniciar_tarea(
                lambda p, c: exportacion.exportar_lote(
                    self.trabajo, ruta, s["nombre_salida"], s, p, c
                ),
                lambda r: self.informe(
                    100,
                    f"{len(r['salidas'])} archivo(s) exportados y decodificados completamente en "
                    + r["carpeta"],
                ),
            )

    def prueba_fusion(self):
        from .puente_resolve import escribir_prueba

        ruta, _ = QFileDialog.getSaveFileName(
            self,
            "Prueba experimental: no certificada en Resolve",
            str(Path(self.trabajo) / "prueba_bisagra.lua"),
            "Archivo Lua de Fusion (*.lua)",
        )
        if ruta:
            try:
                exportacion.validar_ajustes(self.valores(), self.dimensiones_imagen)
                result = escribir_prueba(self.trabajo, ruta, self.fps.text().strip())
                self.estado.setText(
                    "Prueba guardada: "
                    + result["script"]
                    + " · matrices de estimación, sin recorte ni rotación de salida. Requiere comprobar coordenadas y correspondencia en Resolve."
                )
            except Exception as e:
                self.mostrar_error(str(e))

    def fusion_completa(self):
        from .puente_resolve import escribir_completo

        ruta, _ = QFileDialog.getSaveFileName(
            self,
            "Exportar todas las matrices del análisis a Fusion",
            str(Path(self.trabajo) / "bisagra_completa.lua"),
            "Archivo Lua de Fusion (*.lua)",
        )
        if ruta:
            fps = self.fps.text().strip()
            politica = self.politica.currentData()
            self.iniciar_tarea(
                lambda p, c: escribir_completo(self.trabajo, ruta, fps, politica, p, c),
                lambda r: self.informe(
                    100,
                    f"Fusion: {r['frames']} fotogramas, {r['uncorrected']} sin estabilizar por elección explícita. Ejecuta bisagra = dofile([[{r['script']}]]): carga hasta 128 cuadros. Repite bisagra:run() hasta COMPLETE; luego conecta el nuevo nodo. Registro: {r['script']}.import.log",
                ),
            )

    def cancelar_trabajo(self):
        self.detener_reproduccion()
        if self.tarea:
            self.tarea.cancelacion.set()
            self.estado.setText("Cancelando…")

    def reject(self):
        if self._lector_vista and self._lector_vista.isRunning():
            return
        if self.tarea and self.tarea.isRunning():
            self.cancelar_trabajo()
            return
        self.reproductor.stop()
        self.reproductor.setSource(QUrl())
        self.reloj.stop()
        super().reject()

    def closeEvent(self, event):
        if self._lector_vista and self._lector_vista.isRunning():
            event.ignore()
            return
        if self.tarea and self.tarea.isRunning():
            self.cancelar_trabajo()
            event.ignore()
            return
        self.reproductor.stop()
        self.reproductor.setSource(QUrl())
        self.reloj.stop()
        event.accept()
