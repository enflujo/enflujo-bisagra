"""Revisión de referencias físicas con decisiones manuales guardadas por separado."""

import math

import cv2
import numpy as np
from PySide6.QtCore import QPointF, QRect, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QTransform
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from bisagra.proceso import cargar_calibracion

from . import motor, previsualizacion, revision
from .controles import Detalles, propiedad_visual
from .dialogo_exportar_video import Tarea, imagen_qt
from .estabilizacion import abrir_estado

CAUSAS = {
    "no_physical_reference": "No se encontró una referencia física fiable. No hay matriz que aprobar.",
    "displacement_outside_capture_limits": "El desplazamiento supera los límites de la captura; revisa si es la misma perforación.",
    "geometry_changed_requires_new_capture_calibration": "Cambió la geometría; necesita otra calibración.",
    "physical_references_disagree": "Las referencias físicas discrepan; no hay una corrección aceptada.",
    "physical_consensus": "Corrección estimada mediante referencias físicas.",
    "physical_landmark_consensus": "Traslación y giro medidos en esquinas físicas independientes.",
    "physical_region_consensus": "Traslación que mantiene las regiones físicas dentro del error de ajuste permitido.",
    "physical_geometry_disagrees": "Las esquinas visibles no sostienen una corrección física coherente.",
}


class VisorAjusteManual(QLabel):
    """Visor con zoom, paneo y gestos de corrección en coordenadas de imagen."""

    trasladada = Signal(float, float)

    def __init__(self):
        super().__init__()
        self.imagen_qt = None
        self.ultimo = None
        self.rect = QRect()
        self.transform = QTransform()
        self.superposicion = None
        self.ampliacion = 1.0
        self.desplazamiento = QPointF()
        self.desplazando = False
        self.setMinimumSize(240, 200)
        self.setCursor(Qt.OpenHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)

    def keyPressEvent(self, event):
        pasos = {
            Qt.Key_Left: (-1, 0),
            Qt.Key_Right: (1, 0),
            Qt.Key_Up: (0, -1),
            Qt.Key_Down: (0, 1),
        }
        if self.imagen_qt is not None and event.key() in pasos:
            x, y = pasos[event.key()]
            factor = (
                10
                if event.modifiers() & Qt.ShiftModifier
                else (0.1 if event.modifiers() & Qt.ControlModifier else 1)
            )
            self.trasladada.emit(x * factor, y * factor)
            event.accept()
            return
        super().keyPressEvent(event)

    def establecer_imagen(self, pic):
        self.imagen_qt = imagen_qt(pic)
        self.update()

    def establecer_matriz(self, m):
        self.transform = QTransform(m[0, 0], m[1, 0], m[0, 1], m[1, 1], m[0, 2], m[1, 2])
        self.update()

    def paintEvent(self, event):
        if self.imagen_qt is None:
            return super().paintEvent(event)
        tamano = self.imagen_qt.size().scaled(self.size(), Qt.KeepAspectRatio) * self.ampliacion
        self.rect = QRect(
            round((self.width() - tamano.width()) / 2 + self.desplazamiento.x()),
            round((self.height() - tamano.height()) / 2 + self.desplazamiento.y()),
            tamano.width(),
            tamano.height(),
        )
        p = QPainter(self)
        p.fillRect(self.rect, QColor("#10171b"))
        p.setClipRect(self.rect)
        p.translate(self.rect.x(), self.rect.y())
        p.scale(
            self.rect.width() / self.imagen_qt.width(), self.rect.height() / self.imagen_qt.height()
        )
        p.save()
        p.setTransform(self.transform, True)
        p.drawImage(0, 0, self.imagen_qt)
        p.restore()
        if self.superposicion is not None:
            p.drawImage(0, 0, self.superposicion)

    def mousePressEvent(self, event):
        if (
            event.button() == Qt.LeftButton
            and self.imagen_qt
            and self.rect.contains(event.position().toPoint())
        ):
            self.setFocus()
            self.ultimo = event.position()
            self.setCursor(Qt.ClosedHandCursor)
        elif event.button() == Qt.MiddleButton:
            self.ultimo = event.position()
            self.desplazando = True

    def mouseMoveEvent(self, event):
        if self.ultimo is not None and self.rect.width():
            delta = event.position() - self.ultimo
            self.ultimo = event.position()
            if self.desplazando:
                self.desplazamiento += delta
                self.update()
            else:
                self.trasladada.emit(
                    delta.x() * self.imagen_qt.width() / self.rect.width(),
                    delta.y() * self.imagen_qt.height() / self.rect.height(),
                )

    def mouseReleaseEvent(self, event):
        self.ultimo = None
        self.desplazando = False
        self.setCursor(Qt.OpenHandCursor)

    def wheelEvent(self, event):
        anterior = self.ampliacion
        self.ampliacion = max(
            1.0, min(12.0, anterior * (1.25 if event.angleDelta().y() > 0 else 0.8))
        )
        factor = self.ampliacion / anterior
        self.desplazamiento = (event.position() - QPointF(self.width() / 2, self.height() / 2)) * (
            1 - factor
        ) + self.desplazamiento * factor
        if self.ampliacion == 1:
            self.desplazamiento = QPointF()
        self.update()
        event.accept()


class DialogoRevision(QDialog):
    """Cola de revisión que separa las ediciones pendientes de las decisiones guardadas."""

    decisions_changed = Signal()

    def __init__(self, trabajo, ordinal=None, parent=None, state=None, scope_ordinals=None):
        super().__init__(parent)
        self.setWindowTitle("bisagra · Revisión de cuadros")
        self.resize(1220, 820)
        self.trabajo = trabajo
        self.estado_trabajo = state or abrir_estado(trabajo)
        self.originales = self.estado_trabajo.get("raw_rows", self.estado_trabajo["rows"])
        self.filas = self.estado_trabajo["rows"]
        self.especificacion = self.estado_trabajo["spec"]
        self.todas_filas = self.filas
        self.alcance = (
            set(scope_ordinals)
            if scope_ordinals is not None
            else {r["ordinal"] for r in self.originales}
        )
        self.originales = [r for r in self.originales if r["ordinal"] in self.alcance]
        self.filas = [r for r in self.filas if r["ordinal"] in self.alcance]
        if not self.originales:
            raise ValueError("Este tramo no contiene cuadros medidos.")
        self.ordinales = [r["ordinal"] for r in self.originales]
        self.indice = self.ordinales.index(ordinal) if ordinal in self.ordinales else 0
        if ordinal not in self.ordinales:
            self.indice = next(
                (i for i, r in enumerate(self.filas) if revision.estado_revision(r) == "review"),
                next(
                    (
                        i
                        for i, r in enumerate(self.filas)
                        if revision.estado_revision(r) == "warning"
                    ),
                    0,
                ),
            )
        self.cola = sorted(
            {
                r["ordinal"]
                for r in self.filas
                if revision.necesita_revision(r) or r.get("review_decision")
            }
            | {self.ordinales[self.indice]}
        )
        self.sin_guardar = False
        self.cargando = False
        self.alcance_limitado = scope_ordinals is not None
        self._cache_revision = {}
        self.calibracion, self.perfil, self.referencia, _ = cargar_calibracion(
            __import__("pathlib").Path(trabajo) / "calibration"
        )
        self.trabajador = None
        self.g = None
        contenido = QWidget()
        disposicion = QVBoxLayout(contenido)
        self.etiqueta_alcance = QLabel(
            ("Tramo seleccionado: " if self.alcance_limitado else "Análisis guardado: ")
            + self.originales[0]["source"]["name"]
            + " → "
            + self.originales[-1]["source"]["name"]
            + f" · {len(self.originales)} cuadros medidos"
        )
        self.etiqueta_alcance.setWordWrap(True)
        self.resumen = QLabel()
        self.resumen.setWordWrap(True)
        disposicion.addWidget(self.resumen)
        self.filtro_cola = QComboBox()
        self.filtro_cola.addItems(
            [
                "Sin corrección fiable",
                "Avisos con corrección disponible",
                "Todos los pendientes y revisados",
            ]
        )
        state = revision.estado_revision(self.filas[self.indice])
        self._modo_filtro = {"review": 0, "warning": 1}.get(state, 2)
        self.filtro_cola.setCurrentIndex(self._modo_filtro)
        self.cola = self.cola_filtrada()
        self.filtro_cola.currentIndexChanged.connect(self.cambiar_filtro)
        disposicion.addWidget(self.filtro_cola)
        ayuda = Detalles(
            "Ayuda de revisión",
            "Los avisos tienen corrección y no impiden exportar. Cian = borde de referencia. Arrastra la imagen derecha para alinear. Flechas: 1 píxel de análisis; Ctrl: 0,1; Mayús: 10. Rueda: ampliar; botón central: desplazar.",
        )
        ayuda.columna.addWidget(self.etiqueta_alcance)
        disposicion.addWidget(ayuda)
        navegacion = QHBoxLayout()
        disposicion.addLayout(navegacion)
        self.previous = QPushButton("Anterior de la lista")
        self.previous.clicked.connect(lambda: self.navegar(-1))
        navegacion.addWidget(self.previous)
        self.fotograma = QSpinBox()
        self.fotograma.setRange(min(self.ordinales), max(self.ordinales))
        self.fotograma.setValue(self.ordinales[self.indice])
        navegacion.addWidget(QLabel("Índice original"))
        navegacion.addWidget(self.fotograma)
        self.ir = QPushButton("Ir")
        self.ir.clicked.connect(self.ir_a)
        navegacion.addWidget(self.ir)
        self.next = QPushButton("Siguiente de la lista")
        self.next.clicked.connect(lambda: self.navegar(1))
        navegacion.addWidget(self.next)
        self.siguiente_pendiente = QPushButton("Siguiente pendiente")
        self.siguiente_pendiente.clicked.connect(self.buscar_pendiente)
        navegacion.addWidget(self.siguiente_pendiente)
        self.descripcion = QLabel()
        self.descripcion.setWordWrap(True)
        disposicion.addWidget(self.descripcion)
        self.decision_guardada = QLabel()
        self.decision_guardada.setWordWrap(True)
        disposicion.addWidget(self.decision_guardada)
        cuerpo = QHBoxLayout()
        disposicion.addLayout(cuerpo, 1)
        self.tabla_cola = QTableWidget(0, 2)
        self.tabla_cola.setHorizontalHeaderLabels(["Fotograma", "Estado"])
        self.tabla_cola.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.tabla_cola.setColumnWidth(0, 130)
        self.tabla_cola.horizontalHeader().setStretchLastSection(True)
        self.tabla_cola.verticalHeader().hide()
        self.tabla_cola.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tabla_cola.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.tabla_cola.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tabla_cola.setMaximumWidth(330)
        self.tabla_cola.cellClicked.connect(self.elegir_cola)
        cuerpo.addWidget(self.tabla_cola)
        self.antes = VisorAjusteManual()
        self.despues = VisorAjusteManual()
        cuerpo.addWidget(self.antes)
        cuerpo.addWidget(self.despues)
        self.despues.trasladada.connect(self.ajustar_arrastre)
        self.ayuda_accion = QLabel()
        self.ayuda_accion.setWordWrap(True)
        disposicion.addWidget(self.ayuda_accion)
        ajustes = QHBoxLayout()
        disposicion.addLayout(ajustes)
        self.dx = QDoubleSpinBox()
        self.dy = QDoubleSpinBox()
        self.angulo = QDoubleSpinBox()
        for text, control, limite in [
            ("X (píxeles originales)", self.dx, 32768),
            ("Y (píxeles originales)", self.dy, 32768),
            ("Giro °", self.angulo, 180),
        ]:
            control.setRange(-limite, limite)
            control.setDecimals(3)
            control.setSingleStep(0.1)
            ajustes.addWidget(QLabel(text))
            ajustes.addWidget(control)
            control.valueChanged.connect(self.marcar_edicion)
        self.motivo = QLineEdit("Revisión visual del fotograma")
        self.motivo.setPlaceholderText("Motivo de la decisión")
        disposicion.addWidget(self.motivo)
        acciones = QGridLayout()
        self.aprobar = QPushButton("Validar estimación original")
        self.ajuste_manual = QPushButton("Validar mi ajuste manual")
        self.conservar = QPushButton("Conservar sin estabilizar")
        self.excluir = QPushButton("Excluir de vídeo")
        self.excluir.setToolTip("Excluye este cuadro del vídeo y acorta su duración")
        self.pendientes = QPushButton("Quitar decisión")
        for indice, (boton, accion) in enumerate(
            [
                (self.aprobar, "approve"),
                (self.ajuste_manual, "manual"),
                (self.conservar, "keep"),
                (self.excluir, "exclude"),
                (self.pendientes, "pending"),
            ]
        ):
            acciones.addWidget(boton, indice // 3, indice % 3)
            boton.clicked.connect(lambda checked=False, a=accion: self.guardar_decision(a))
        self.validar_seleccion = QPushButton("Validar estimaciones seleccionadas")
        self.validar_seleccion.clicked.connect(self.validar_seleccionadas)
        acciones.addWidget(self.validar_seleccion, 1, 2)
        self.validar_seleccion.setToolTip(
            "Selecciona filas con Ctrl o Mayús. Valida la estimación original de cada cuadro; los ajustes manuales se guardan individualmente."
        )
        disposicion.addWidget(
            Detalles(
                "Excluir acorta el vídeo · compatibilidad con Fusion",
                "Las decisiones no modifican las estimaciones originales. Fusion no corta tiempo con un Transform: resuelve los cortes allí o conserva el cuadro. JSON y CSV conservan el índice original y la exclusión; quien use esos datos debe aplicarla.",
            )
        )
        self.mensaje = QLabel()
        self.mensaje.setWordWrap(True)
        disposicion.addWidget(self.mensaje)
        zona = QScrollArea()
        zona.setWidgetResizable(True)
        zona.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        zona.setWidget(contenido)
        general = QVBoxLayout(self)
        general.setContentsMargins(0, 0, 0, 0)
        general.addWidget(zona, 1)
        general.addLayout(acciones)
        self.cargar_fotograma()

    def ocupado(self, value):
        self.cargando = value
        for w in [
            self.previous,
            self.next,
            self.siguiente_pendiente,
            self.ir,
            self.fotograma,
            self.dx,
            self.dy,
            self.angulo,
            self.aprobar,
            self.ajuste_manual,
            self.conservar,
            self.excluir,
            self.pendientes,
            self.tabla_cola,
            self.filtro_cola,
            self.validar_seleccion,
        ]:
            w.setEnabled(not value)

    def cola_filtrada(self):
        """Obtiene los ordinales de la cola según el filtro y las decisiones efectivas."""
        modo = self.filtro_cola.currentIndex()
        seleccionados = self.ordinales[self.indice]
        if modo == 2:
            return sorted(
                {
                    r["ordinal"]
                    for r in self.filas
                    if revision.necesita_revision(r) or r.get("review_decision")
                }
                | {seleccionados}
            )

        def matches(raw, fila):
            if modo == 0:
                return revision.estado_revision(fila) == "review" or (
                    raw.get("status") != "accepted" and bool(fila.get("review_decision"))
                )
            return revision.estado_revision(fila) == "warning" or (
                raw.get("status") == "accepted"
                and bool(raw.get("warnings"))
                and bool(fila.get("review_decision"))
            )

        return sorted(
            {r["ordinal"] for raw, r in zip(self.originales, self.filas) if matches(raw, r)}
            | {seleccionados}
        )

    def cambiar_filtro(self, index):
        if self.cargando or not self.descartar_cambios():
            self.filtro_cola.blockSignals(True)
            self.filtro_cola.setCurrentIndex(self._modo_filtro)
            self.filtro_cola.blockSignals(False)
            return
        if self.sin_guardar:
            self.sin_guardar = False
            self.restaurar_vista()
        self._modo_filtro = index
        self._ordinales_cola = None
        if not self.pendientes_del_filtro(self.filas[self.indice]):
            destino = next(
                (i for i, r in enumerate(self.filas) if self.pendientes_del_filtro(r)), None
            )
            if destino is not None:
                self.indice = destino
                self.cola = self.cola_filtrada()
                self.cargar_fotograma()
                return
        self.cola = self.cola_filtrada()
        self.actualizar_etiquetas(True)

    def pendientes_del_filtro(self, fila):
        state = revision.estado_revision(fila)
        modo = self.filtro_cola.currentIndex()
        return (
            state == ("review" if modo == 0 else "warning")
            if modo != 2
            else revision.necesita_revision(fila)
        )

    def actualizar_etiquetas(self, rebuild_queue=False):
        rebuild_queue = rebuild_queue or getattr(self, "_ordinales_cola", None) != tuple(self.cola)
        if rebuild_queue or not hasattr(self, "_conteos"):
            self._conteos = (
                sum(revision.necesita_revision(r) for r in self.filas),
                sum(revision.necesita_revision(r) for r in self.todas_filas),
                sum(bool(r.get("review_decision")) for r in self.filas),
                sum(revision.estado_revision(r) == "review" for r in self.filas),
                sum(revision.estado_revision(r) == "warning" for r in self.filas),
            )
        pendiente, globales_pendiente, legible, faltante, avisos = self._conteos
        filtro_pendiente = (
            sum(self.pendientes_del_filtro(r) for r in self.filas)
            if rebuild_queue or not hasattr(self, "_filtrar_pendientes")
            else self._filtrar_pendientes
        )
        self._filtrar_pendientes = filtro_pendiente
        text = (
            f"{pendiente} pendientes en "
            + ("este tramo" if self.alcance_limitado else "los cuadros medidos")
            + f" · {legible} decisiones guardadas"
        )
        text += f" · {faltante} sin corrección · {avisos} avisos con corrección"
        if not pendiente:
            text = (
                "REVISIÓN TERMINADA: no quedan pendientes en "
                + ("este tramo" if self.alcance_limitado else "los cuadros medidos")
                + f" · {legible} decisiones guardadas"
            )
        if self.alcance_limitado:
            text += f" · {globales_pendiente} pendientes en todo el análisis"
        if self.filtro_cola.currentIndex() != 2:
            text += f" · {filtro_pendiente} pendientes en el filtro actual"
        if not self.estado_trabajo.get("complete"):
            text += (
                " · El análisis aún no está completo: pueden aparecer más pendientes al continuar."
            )
        self.resumen.setText(text)
        propiedad_visual(self.resumen, "tono", "aviso" if pendiente else "listo")
        titulo, color = revision.distintivo(self.efectiva)
        if self.sin_guardar:
            titulo = "AJUSTE SIN GUARDAR · AÚN NO VALIDADO"
            color = "#efbf58"
        self.descripcion.setText(
            f"{self.fila['source']['name']} · índice {self.fila['ordinal']} · {titulo}"
        )
        self.descripcion.setStyleSheet(
            f"background:#172128;color:{color};padding:10px;font-size:15px;font-weight:600;border:2px solid {color};border-radius:4px"
        )
        decision = self.efectiva.get("review_decision", {})
        self.decision_guardada.setText(
            "Decisión guardada: "
            + revision.ACCIONES.get(decision.get("action"), "Sin decisión manual")
            + (" · Ajuste sin guardar" if self.sin_guardar else "")
        )
        propiedad_visual(self.decision_guardada, "tono", "aviso" if self.sin_guardar else "neutro")
        self.decision_guardada.setVisible(bool(decision) or self.sin_guardar)
        propiedad_visual(
            self.aprobar,
            "principal",
            not self.sin_guardar and self.fila.get("status") == "accepted",
        )
        propiedad_visual(self.ajuste_manual, "principal", self.sin_guardar)
        if rebuild_queue:
            self._ordinales_cola = tuple(self.cola)
            self._posiciones_cola = {ordinal: i for i, ordinal in enumerate(self.cola)}
            por_id = {r["ordinal"]: r for r in self.filas}
            self.tabla_cola.setUpdatesEnabled(False)
            self.tabla_cola.blockSignals(True)
            self.tabla_cola.setRowCount(len(self.cola))
            for i, ordinal in enumerate(self.cola):
                fila = por_id[ordinal]
                etiqueta, color = revision.distintivo(fila)
                for j, value in enumerate([fila["source"]["name"], etiqueta]):
                    elemento = QTableWidgetItem(value)
                    colores_texto = {
                        "review": "#982d2d",
                        "warning": "#775000",
                        "accepted": "#20533c",
                        "approve": "#245883",
                        "manual": "#245883",
                        "keep": "#85501e",
                        "exclude": "#68428a",
                    }
                    elemento.setForeground(QColor(colores_texto[revision.estado_revision(fila)]))
                    elemento.setToolTip(f"Índice {ordinal} · {etiqueta}")
                    self.tabla_cola.setItem(i, j, elemento)
                if ordinal == self.fila["ordinal"]:
                    self.tabla_cola.selectRow(i)
            self.tabla_cola.blockSignals(False)
            self.tabla_cola.setUpdatesEnabled(True)
        seleccionados = self._posiciones_cola[self.fila["ordinal"]]
        if self.tabla_cola.currentRow() != seleccionados:
            self.tabla_cola.selectRow(seleccionados)
        self.tabla_cola.setToolTip(
            "Cada fila es un fotograma. Selecciona varias con Ctrl o Mayús y pulsa «Validar estimaciones seleccionadas»."
        )
        validos = (
            self.fila.get("status") == "accepted"
            and self.fila.get("matrix_source_to_reference_original") is not None
        )
        if self.sin_guardar:
            pista = "Hay un ajuste sin guardar. Pulsa «Validar mi ajuste manual» para validar esta corrección; mover controles no guarda la decisión."
        elif validos:
            pista = "Si la perforación coincide con el contorno cian, pulsa «Validar estimación original». Si ajustas X/Y o giro, pulsa «Validar mi ajuste manual»."
        else:
            pista = "No hay estimación válida que aprobar. Alinea la perforación con el contorno cian y pulsa «Validar mi ajuste manual», o elige conservar sin estabilizar / excluir."
        causa = CAUSAS.get(self.fila.get("reason"), self.fila.get("reason", ""))
        if "large_physical_jump_verify_segment" in self.efectiva.get("warnings", []):
            causa += " Aviso: salto grande de la corrección entre cuadros; comprueba que se siguió la misma referencia física."
        self.ayuda_accion.setText(causa + " " + pista)
        self.aprobar.setToolTip(
            "Guarda la aprobación de la estimación original de este único cuadro."
            if validos
            else "No hay una matriz válida que aprobar: ajusta manualmente o elige conservar/excluir."
        )
        if not self.cargando:
            self.aprobar.setEnabled(validos and self.g is not None and not self.sin_guardar)
            self.ajuste_manual.setEnabled(
                self.g is not None and self.misma_geometria and self.sin_guardar
            )
            self.validar_seleccion.setEnabled(self.g is not None and not self.sin_guardar)
            self.pendientes.setEnabled(bool(self.efectiva.get("review_decision")))
            self.siguiente_pendiente.setEnabled(bool(filtro_pendiente))
            posicion = self.cola.index(self.fila["ordinal"])
            self.previous.setEnabled(posicion > 0)
            self.next.setEnabled(posicion < len(self.cola) - 1)

    def cargar_fotograma(self):
        """Selecciona y lee un cuadro conservando la cola y el ajuste pendiente."""
        self.fila = self.originales[self.indice]
        self.efectiva = self.filas[self.indice]
        self.fotograma.setValue(self.fila["ordinal"])
        self.g = None
        self.sin_guardar = False
        self.misma_geometria = False
        self.ocupado(True)
        for vista in [self.antes, self.despues]:
            vista.pic = None
            vista.clear()
            vista.update()
        self.actualizar_etiquetas()
        self.mensaje.setText("Cargando este original…")
        raiz = self.especificacion["source_root"]
        entrada = self.fila["source"]
        ancho = self.perfil["settings"]["max_width"]
        self.trabajador = Tarea(
            lambda p, c: previsualizacion.vista_original(
                raiz, entrada, ancho, motor.leer_verificado
            )
        )
        self.trabajador.terminada.connect(self.fotograma_cargado)
        self.trabajador.fallida.connect(self.fallida)
        self.trabajador.finished.connect(self.terminar_carga)
        self.trabajador.start()

    def terminar_carga(self):
        self.ocupado(False)
        self.actualizar_etiquetas()

    def fallida(self, text):
        self.mensaje.setText(text)
        self.misma_geometria = False

    def fotograma_cargado(self, result):
        """Aplica una lectura, verifica geometría y prepara la superposición de referencias."""
        self.g, self.meta = result
        self.misma_geometria = (
            self.meta["original_shape"] == self.calibracion["reference_meta"]["original_shape"]
        )

        def display(g):
            return cv2.cvtColor(np.uint8(np.clip(g, 0, 1) ** (1 / 2.2) * 255), cv2.COLOR_GRAY2BGR)

        pic = self.g
        self.antes.establecer_imagen(pic)
        self.despues.establecer_imagen(pic)
        if self.despues.superposicion is None:
            referencia = display(self.referencia)
            superposicion = np.zeros((*self.referencia.shape, 4), np.uint8)
            for ancla in self.calibracion["anchors"]:
                x, y, bw, bh = ancla["box"]
                borde = cv2.Canny(referencia[y : y + bh, x : x + bw, 0], 60, 150) > 0
                superposicion[y : y + bh, x : x + bw][borde] = (255, 210, 50, 255)
                cx, cy = map(round, ancla["center"])
                cv2.drawMarker(
                    superposicion, (cx, cy), (255, 210, 50, 255), cv2.MARKER_CROSS, 18, 1
                )
            rgba = cv2.cvtColor(superposicion, cv2.COLOR_BGRA2RGBA)
            self.despues.superposicion = QImage(
                rgba.data, rgba.shape[1], rgba.shape[0], rgba.strides[0], QImage.Format_RGBA8888
            ).copy()
        self.restaurar_vista()
        self.mensaje.setText(
            "Izquierda: original. Derecha: corrección actual con la referencia física superpuesta."
        )

    def restaurar_vista(self):
        m = np.asarray(
            self.efectiva.get("matrix_source_to_reference_original") or np.eye(3), dtype=float
        )
        angulo = math.degrees(math.atan2(-m[1, 0], m[0, 0]))
        h, w = self.calibracion["reference_meta"]["original_shape"]
        giro = cv2.getRotationMatrix2D(((w - 1) / 2, (h - 1) / 2), angulo, 1)
        for control, value in [
            (self.dx, m[0, 2] - giro[0, 2]),
            (self.dy, m[1, 2] - giro[1, 2]),
            (self.angulo, angulo),
        ]:
            control.blockSignals(True)
            control.setValue(value)
            control.blockSignals(False)
        self.representacion()

    def matriz_actual(self):
        """Construye la corrección rígida manual en píxeles originales de la referencia."""
        h, w = self.calibracion["reference_meta"]["original_shape"]
        m = np.eye(3)
        m[:2] = cv2.getRotationMatrix2D(((w - 1) / 2, (h - 1) / 2), self.angulo.value(), 1)
        m[:2, 2] += [self.dx.value(), self.dy.value()]
        return m

    def representacion(self, *args):
        if self.g is None:
            return
        R = np.asarray(self.calibracion["reference_meta"]["analysis_to_original"])
        S = np.asarray(self.meta["analysis_to_original"])
        self.despues.establecer_matriz(np.linalg.inv(R) @ self.matriz_actual() @ S)

    def ajustar_arrastre(self, x, y):
        """Convierte un gesto del visor en desplazamiento del ajuste manual actual."""
        if self.g is None:
            return
        escala = np.diag(self.calibracion["reference_meta"]["analysis_to_original"])[:2]
        self.dx.blockSignals(True)
        self.dy.blockSignals(True)
        self.dx.setValue(self.dx.value() + x * escala[0])
        self.dy.setValue(self.dy.value() + y * escala[1])
        self.dx.blockSignals(False)
        self.dy.blockSignals(False)
        self.marcar_edicion()

    def marcar_edicion(self, *args):
        if self.g is None:
            return
        primero = not self.sin_guardar
        self.sin_guardar = True
        self.representacion()
        if primero:
            self.actualizar_etiquetas(False)

    def guardar_decision(self, accion):
        """Guarda una acción para el cuadro actual mediante la validación del conjunto."""
        try:
            revision.guardar_decision(
                self.trabajo,
                self.fila,
                accion,
                self.motivo.text(),
                self.matriz_actual() if accion == "manual" else None,
            )
            actual = abrir_estado(self.trabajo, self._cache_revision)
            self.estado_trabajo = actual
            self.todas_filas = actual["rows"]
            self.filas = [r for r in actual["rows"] if r["ordinal"] in self.alcance]
            self.originales = [r for r in actual["raw_rows"] if r["ordinal"] in self.alcance]
            self.ordinales = [r["ordinal"] for r in self.originales]
            self.indice = self.ordinales.index(self.fila["ordinal"])
            self.fila = self.originales[self.indice]
            self.efectiva = self.filas[self.indice]
            self.sin_guardar = False
            self.fotograma.setRange(min(self.ordinales), max(self.ordinales))
            self.mensaje.setText(
                "Guardado: " + revision.ACCIONES[accion] + ". Las entregas usarán esta decisión."
            )
            self.decisions_changed.emit()
            if self.g is not None:
                self.restaurar_vista()
            self.actualizar_etiquetas(True)
            if accion != "pending":
                self.buscar_pendiente()
        except Exception as e:
            self.mensaje.setText(str(e))

    def validar_seleccionadas(self):
        """Guarda decisiones solo después de validar todas las filas seleccionadas."""
        if self.cargando or self.sin_guardar:
            return
        ordinales = {
            self.cola[indice.row()] for indice in self.tabla_cola.selectionModel().selectedRows()
        }
        filas = [r for r in self.originales if r["ordinal"] in ordinales]
        try:
            revision.guardar_decisiones(self.trabajo, filas, "approve", self.motivo.text())
            actual = abrir_estado(self.trabajo, self._cache_revision)
            self.estado_trabajo = actual
            self.todas_filas = actual["rows"]
            self.filas = [r for r in actual["rows"] if r["ordinal"] in self.alcance]
            self.efectiva = self.filas[self.indice]
            self.restaurar_vista()
            self.actualizar_etiquetas(True)
            self.decisions_changed.emit()
            self.buscar_pendiente()
        except Exception as error:
            self.mensaje.setText(str(error))

    def descartar_cambios(self):
        """Solicita confirmación antes de abandonar una corrección manual sin guardar."""
        if not self.sin_guardar:
            return True
        return (
            QMessageBox.question(
                self,
                "Ajuste sin guardar",
                "Este ajuste no está validado. ¿Descartar el ajuste y continuar?",
                QMessageBox.Discard | QMessageBox.Cancel,
                QMessageBox.Cancel,
            )
            == QMessageBox.Discard
        )

    def mover_a(self, ordinal):
        if self.cargando or ordinal == self.fila["ordinal"]:
            return
        if not self.descartar_cambios():
            self.actualizar_etiquetas()
            return
        if ordinal not in self.cola:
            self.cola = sorted(self.cola + [ordinal])
        self.indice = self.ordinales.index(ordinal)
        self.cargar_fotograma()

    def elegir_cola(self, fila, col):
        if len(self.tabla_cola.selectionModel().selectedRows()) <= 1:
            self.mover_a(self.cola[fila])

    def navegar(self, d):
        """Mueve la selección dentro de la cola conservando los límites y las ediciones pendientes."""
        posicion = self.cola.index(self.fila["ordinal"]) + d
        if 0 <= posicion < len(self.cola):
            self.mover_a(self.cola[posicion])

    def ir_a(self):
        if self.fotograma.value() in self.ordinales:
            self.mover_a(self.fotograma.value())
        else:
            self.mensaje.setText(
                "Ese cuadro no pertenece a este tramo medido. Cierra la revisión y selecciona otro tramo para revisarlo."
            )

    def buscar_pendiente(self):
        for d in range(1, len(self.filas) + 1):
            i = (self.indice + d) % len(self.filas)
            if self.pendientes_del_filtro(self.filas[i]):
                self.mover_a(self.filas[i]["ordinal"])
                return
        self.mensaje.setText(
            "No quedan pendientes en este filtro. Puedes cambiar de filtro o cerrar la revisión; las decisiones ya están guardadas."
        )
        self.actualizar_etiquetas()

    def reject(self):
        if self.trabajador and self.trabajador.isRunning():
            self.mensaje.setText("Espera a que termine de leer este original.")
            return
        if not self.descartar_cambios():
            return
        super().reject()

    def closeEvent(self, event):
        if self.trabajador and self.trabajador.isRunning():
            event.ignore()
            return
        if not self.descartar_cambios():
            event.ignore()
            return
        event.accept()
