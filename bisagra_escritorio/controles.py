"""Señales visuales compartidas por las etapas de bisagra."""

from pathlib import Path

from PySide6.QtCore import QSize
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QLabel, QPushButton, QStyle, QVBoxLayout, QWidget


def propiedad_visual(control, nombre, valor):
    """Actualiza una propiedad de estilo sin reconstruir el control ni perder foco."""
    if control.property(nombre) == valor:
        return
    control.setProperty(nombre, valor)
    control.style().unpolish(control)
    control.style().polish(control)
    control.update()


def actualizar_transporte(boton, activo):
    """El icono expresa la acción; el fondo indica la reproducción activa."""
    accion = "Pausar" if activo else "Reproducir"
    boton.setText("")
    boton.setIcon(
        QIcon(
            str(Path(__file__).parent / "recursos" / ("pausa.svg" if activo else "reproducir.svg"))
        )
    )
    boton.setIconSize(QSize(20, 20))
    boton.setFixedWidth(44)
    boton.setToolTip(accion)
    boton.setAccessibleName(accion)
    boton.setAccessibleDescription("Reproduciendo" if activo else "En pausa")
    propiedad_visual(boton, "transporte", True)
    propiedad_visual(boton, "activo", activo)


class Detalles(QWidget):
    """Ayuda o ajustes secundarios, accesibles con ratón y teclado."""

    def __init__(self, titulo, texto=None, parent=None):
        super().__init__(parent)
        disposicion = QVBoxLayout(self)
        disposicion.setContentsMargins(0, 0, 0, 0)
        self.boton = QPushButton()
        self.boton.setCheckable(True)
        self.boton.setAccessibleName(titulo)
        self.contenido = QWidget()
        self.columna = QVBoxLayout(self.contenido)
        self.columna.setContentsMargins(8, 4, 8, 8)
        if texto:
            etiqueta = QLabel(texto)
            etiqueta.setWordWrap(True)
            self.columna.addWidget(etiqueta)
        disposicion.addWidget(self.boton)
        disposicion.addWidget(self.contenido)
        self.contenido.hide()

        def desplegar(abierto):
            self.boton.setText(titulo)
            self.boton.setIcon(
                self.style().standardIcon(QStyle.SP_ArrowDown if abierto else QStyle.SP_ArrowRight)
            )
            self.boton.setIconSize(QSize(12, 12))
            self.contenido.setVisible(abierto)
            self.boton.setAccessibleDescription("Expandido" if abierto else "Contraído")

        self.boton.toggled.connect(desplegar)
        desplegar(False)
