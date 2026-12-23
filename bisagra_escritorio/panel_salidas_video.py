"""Selección de derivados, calidad y muestras de video."""

import math
from fractions import Fraction

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QLabel,
    QLineEdit,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from . import exportacion


class OpcionesCodificador(QGroupBox):
    """Calidad y velocidad de un codificador concreto, conservadas al cambiar de motor."""

    cambiadas = Signal()

    def __init__(self, preset, ajustes, parent=None):
        gpu = preset == "h264_nvenc"
        super().__init__("Calidad H.264 · " + ("NVIDIA" if gpu else "CPU"), parent)
        self.parametro = "cq" if gpu else "crf"
        self.calidad = QComboBox()
        for nombre, valor in exportacion.CALIDADES.items():
            self.calidad.addItem(
                nombre.capitalize() + f" · {self.parametro.upper()} {valor}", valor
            )
        self.calidad.addItem("Personalizada", -1)
        self.valor = QSpinBox()
        self.valor.setRange(1 if gpu else 0, 51)
        self.valor.setToolTip(
            "Un valor menor suele conservar más detalle y producir archivos mayores. CRF y CQ no son equivalentes."
        )
        self.velocidad = QComboBox()
        opciones = (
            [
                (
                    f"p{i}",
                    f"P{i} · "
                    + ("más rápida" if i == 1 else "más lenta" if i == 7 else "intermedia"),
                )
                for i in range(1, 8)
            ]
            if gpu
            else [("fast", "Rápida · fast"), ("medium", "Media · medium"), ("slow", "Lenta · slow")]
        )
        for clave, etiqueta in opciones:
            self.velocidad.addItem(etiqueta, clave)
        self.velocidad.setToolTip(
            "Controla el tiempo dedicado a comprimir; no cambia los fps del video."
        )
        formulario = QFormLayout(self)
        formulario.addRow("Calidad", self.calidad)
        formulario.addRow(self.parametro.upper(), self.valor)
        formulario.addRow("Velocidad de codificación", self.velocidad)
        self.aplicar(exportacion.codificacion(ajustes, preset))
        self.calidad.currentIndexChanged.connect(self.elegir_calidad)
        self.valor.valueChanged.connect(self.cambiar_valor)
        self.velocidad.currentIndexChanged.connect(self.cambiadas.emit)

    def aplicar(self, valores):
        self.valor.setValue(valores[self.parametro])
        indice = self.calidad.findData(valores[self.parametro])
        self.calidad.setCurrentIndex(indice if indice >= 0 else self.calidad.findData(-1))
        self.velocidad.setCurrentIndex(self.velocidad.findData(valores["velocidad"]))

    def elegir_calidad(self):
        if self.calidad.currentData() != -1:
            self.valor.setValue(self.calidad.currentData())
        self.cambiadas.emit()

    def cambiar_valor(self):
        self.calidad.blockSignals(True)
        indice = self.calidad.findData(self.valor.value())
        self.calidad.setCurrentIndex(indice if indice >= 0 else self.calidad.findData(-1))
        self.calidad.blockSignals(False)
        self.cambiadas.emit()

    def valores(self):
        """Devuelve los parámetros efectivos del motor de codificación."""
        return {self.parametro: self.valor.value(), "velocidad": self.velocidad.currentData()}


class PanelSalidasVideo(QWidget):
    """Controles de lote independientes del encuadre y de las medidas del proyecto."""

    cambiadas = Signal()

    def __init__(self, ajustes, cantidad, parent=None):
        super().__init__(parent)
        columna = QVBoxLayout(self)
        columna.setContentsMargins(0, 0, 0, 0)
        self.formatos = {}
        elegidas = exportacion.salidas_elegidas(ajustes)
        for clave, texto in (
            ("prores4444", "ProRes 4444 · MOV · 10 bits de entrada"),
            ("prores422hq", "ProRes 422 HQ · MOV · 10 bits"),
            ("h264", "H.264 · MP4 · 8 bits"),
        ):
            control = QCheckBox(texto)
            control.setChecked(clave in elegidas or clave == "h264" and "h264_nvenc" in elegidas)
            self.formatos[clave] = control
            columna.addWidget(control)
        self.codificador = QComboBox()
        self.codificador.addItem("H.264 con CPU", "h264")
        self.codificador.addItem("H.264 con NVIDIA NVENC", "h264_nvenc")
        self.codificador.setCurrentIndex(1 if "h264_nvenc" in elegidas else 0)
        columna.addWidget(self.codificador)
        self.opciones = {}
        for clave in ("h264", "h264_nvenc"):
            self.opciones[clave] = OpcionesCodificador(clave, ajustes)
            columna.addWidget(self.opciones[clave])
            self.opciones[clave].cambiadas.connect(self.cambio)
        formulario = QFormLayout()
        self.nombre = QLineEdit(ajustes.get("nombre_salida", "estabilizado"))
        self.nombre.setMaxLength(100)
        self.nombre.setToolTip(
            "Escribe el identificador, por ejemplo rollo07. bisagra añade fecha de exportación, códec, dimensiones y versión."
        )
        formulario.addRow("Nombre base de los archivos", self.nombre)
        self.muestra = QCheckBox("Exportar una muestra con los ajustes finales")
        self.muestra.setChecked(ajustes.get("muestra") is not None)
        formulario.addRow(self.muestra)
        self.inicio = QSpinBox()
        self.inicio.setRange(0, max(0, cantidad - 1))
        self.inicio.setValue((ajustes.get("muestra") or {}).get("inicio", 0))
        self.inicio.setToolTip(
            "Índice de salida desde 0, después de quitar los fotogramas excluidos."
        )
        formulario.addRow("Muestra desde índice de salida", self.inicio)
        self.duracion = QDoubleSpinBox()
        self.duracion.setRange(0.1, 30)
        self.duracion.setDecimals(2)
        self.duracion.setSuffix(" s")
        cantidad_muestra = (ajustes.get("muestra") or {}).get("fotogramas")
        self.duracion.setValue(
            float(Fraction(cantidad_muestra, 1) / Fraction(ajustes["fps"]))
            if cantidad_muestra
            else 10
        )
        formulario.addRow("Duración máxima de la muestra", self.duracion)
        columna.addLayout(formulario)
        self.plan = QLabel()
        self.plan.setWordWrap(True)
        columna.addWidget(self.plan)
        for control in self.formatos.values():
            control.toggled.connect(self.cambio)
        self.codificador.currentIndexChanged.connect(self.cambio)
        self.muestra.toggled.connect(self.cambio)
        self.inicio.valueChanged.connect(self.cambio)
        self.duracion.valueChanged.connect(self.cambio)
        self.nombre.textChanged.connect(self.cambio)
        self.cambio()

    def cambio(self):
        activa = self.formatos["h264"].isChecked()
        self.codificador.setVisible(activa)
        for clave, control in self.opciones.items():
            control.setVisible(activa and self.codificador.currentData() == clave)
        self.inicio.setEnabled(self.muestra.isChecked())
        self.duracion.setEnabled(self.muestra.isChecked())
        self.cambiadas.emit()

    def valores(self, fps):
        """Devuelve formatos, calidad y muestra sin incluir geometría del proyecto."""
        salidas = [
            self.codificador.currentData() if clave == "h264" else clave
            for clave, control in self.formatos.items()
            if control.isChecked()
        ]
        try:
            cantidad = max(1, math.ceil(Fraction(str(self.duracion.value())) * Fraction(fps)))
        except (ValueError, ZeroDivisionError):
            cantidad = 1  # validar_ajustes informa de la cadencia inválida.
        return dict(
            salidas=salidas,
            preset=salidas[0] if salidas else "prores4444",
            codificacion={clave: control.valores() for clave, control in self.opciones.items()},
            muestra=dict(inicio=self.inicio.value(), fotogramas=cantidad)
            if self.muestra.isChecked()
            else None,
            nombre_salida=self.nombre.text().strip(),
        )
