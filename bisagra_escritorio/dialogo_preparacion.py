"""Comparación previa del original y la intensidad preparada para medir."""

import cv2
import numpy as np
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
)

from bisagra.detectores import bordes
from bisagra.preparacion import preparar_imagen, validar_preparacion

from . import motor, previsualizacion
from .dialogo_exportar_video import Tarea, imagen_qt
from .fuente import VisorFuente


class DialogoPreparacion(QDialog):
    """Compara ajustes de intensidad sobre una copia y los devuelve solo al aplicarlos."""

    def __init__(self, raiz, entrada, ajustes=None, regiones=(), parent=None):
        super().__init__(parent)
        self.setWindowTitle("Preparar imagen para el motor")
        self.resize(1160, 760)
        self.base = None
        self.preparada = None
        self.regiones = regiones
        ajustes = validar_preparacion(ajustes)
        columna = QVBoxLayout(self)
        texto = QLabel(
            "Original y análisis del mismo fotograma: " + entrada["name"] + "\n"
            "Solo se prepara la imagen de medición. Usa la rueda para ampliar y el botón central para desplazar."
        )
        texto.setWordWrap(True)
        columna.addWidget(texto)
        fila = QHBoxLayout()
        columna.addLayout(fila, 1)
        self.original = VisorFuente()
        self.analisis = VisorFuente()
        for titulo, visor in [("Original", self.original), ("Imagen del motor", self.analisis)]:
            zona = QVBoxLayout()
            zona.addWidget(QLabel(titulo))
            zona.addWidget(visor)
            fila.addLayout(zona, 1)
        controles = QHBoxLayout()
        columna.addLayout(controles)
        self.suavizado = QDoubleSpinBox()
        self.suavizado.setRange(0, 2)
        self.suavizado.setSingleStep(0.1)
        self.suavizado.setDecimals(1)
        self.suavizado.setSpecialValueText("Desactivado")
        self.suavizado.setValue(ajustes["suavizado"])
        self.contraste = QDoubleSpinBox()
        self.contraste.setRange(0, 3)
        self.contraste.setSingleStep(0.25)
        self.contraste.setDecimals(2)
        self.contraste.setSpecialValueText("Desactivado")
        self.contraste.setValue(ajustes["contraste_local"])
        controles.addWidget(QLabel("Suavizado (σ, píxeles de análisis)"))
        controles.addWidget(self.suavizado)
        controles.addWidget(QLabel("Contraste local (CLAHE)"))
        controles.addWidget(self.contraste)
        self.vista = QComboBox()
        self.vista.addItems(["Intensidad del motor", "Bordes · diagnóstico"])
        controles.addWidget(self.vista)
        restablecer = QPushButton("Sin preparación adicional")
        restablecer.clicked.connect(self.restablecer)
        columna.addWidget(restablecer)
        ayuda = QLabel(
            "Orden: suavizado → contraste local. Se aplicará igual a la referencia y a cada fotograma. "
            "CLAHE usa niveles de 8 bits y puede resaltar grano o rayas; el suavizado puede borrar esquinas. "
            "Comprueba varias referencias y vuelve a detectarlas tras cambiar los ajustes."
        )
        ayuda.setWordWrap(True)
        columna.addWidget(ayuda)
        self.estado = QLabel("Cargando original e imagen de análisis…")
        self.estado.setWordWrap(True)
        columna.addWidget(self.estado)
        self.botones = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.aplicar = self.botones.button(QDialogButtonBox.Ok)
        self.aplicar.setText("Aplicar a la próxima detección")
        self.aplicar.setEnabled(False)
        self.botones.button(QDialogButtonBox.Cancel).setText("Cancelar")
        self.botones.accepted.connect(self.accept)
        self.botones.rejected.connect(self.reject)
        columna.addWidget(self.botones)
        self.reloj = QTimer(self)
        self.reloj.setSingleShot(True)
        self.reloj.setInterval(100)
        self.reloj.timeout.connect(self.actualizar)
        self.suavizado.valueChanged.connect(lambda _: self.reloj.start())
        self.contraste.valueChanged.connect(lambda _: self.reloj.start())
        self.vista.currentIndexChanged.connect(lambda _: self.reloj.start())

        def leer(p, c):
            base, meta = previsualizacion.analisis_reducido(
                raiz, entrada, 1200, motor.leer_verificado
            )
            original, _ = previsualizacion.vista_original(
                raiz, entrada, 1200, motor.leer_verificado
            )
            return base, original, meta

        self.trabajador = Tarea(leer)
        self.trabajador.terminada.connect(self.cargada)
        self.trabajador.fallida.connect(self.estado.setText)
        self.trabajador.start()

    def valores(self):
        return {"suavizado": self.suavizado.value(), "contraste_local": self.contraste.value()}

    def restablecer(self):
        self.suavizado.setValue(0)
        self.contraste.setValue(0)

    def cargada(self, resultado):
        self.base, original, self.meta = resultado
        self.original.mostrar(imagen_qt(original))
        self.original.establecer_regiones(self.regiones)
        self.actualizar()
        self.aplicar.setEnabled(True)

    def actualizar(self):
        """Actualiza las vistas original y preparada con los valores actuales del diálogo."""
        if self.base is None:
            return
        self.preparada = preparar_imagen(self.base, self.valores())
        imagen = self.preparada
        if self.vista.currentIndex():
            imagen = bordes(imagen)
            imagen = imagen / max(float(imagen.max()), 1e-6)
        pic = cv2.cvtColor(np.uint8(np.round(np.clip(imagen, 0, 1) * 255)), cv2.COLOR_GRAY2BGR)
        transformacion = self.analisis.transform()
        ajustado = self.analisis.ajustado
        horizontal = self.analisis.horizontalScrollBar().value()
        vertical = self.analisis.verticalScrollBar().value()
        self.analisis.mostrar(imagen_qt(pic))
        self.analisis.establecer_regiones(self.regiones)
        if not ajustado:
            self.analisis.setTransform(transformacion)
            self.analisis.ajustado = False
            self.analisis.horizontalScrollBar().setValue(horizontal)
            self.analisis.verticalScrollBar().setValue(vertical)
        h, w = self.base.shape
        self.estado.setText(
            f"{w} × {h} píxeles de análisis. "
            + (
                "Bordes normalizados solo para inspección; no son la imagen de entrada."
                if self.vista.currentIndex()
                else "Intensidad preparada sin gamma de visualización. Los recuadros indican las referencias actuales."
            )
        )

    def reject(self):
        if self.trabajador.isRunning():
            self.estado.setText("Terminando la lectura antes de cerrar…")
            self.trabajador.finished.connect(super().reject)
            return
        self.reloj.stop()
        super().reject()

    def closeEvent(self, event):
        if self.trabajador.isRunning():
            event.ignore()
            self.reject()
            return
        self.reloj.stop()
        super().closeEvent(event)
