"""Porcentaje continuo, limitado al trabajo realmente terminado."""

from PySide6.QtCore import QEasingCurve, QPropertyAnimation
from PySide6.QtWidgets import QProgressBar


class Progreso(QProgressBar):
    """Anima el porcentaje sin retroceder ni superar el avance confirmado del trabajo."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setRange(0, 10000)
        self.objetivo = 0.0
        self.animacion = QPropertyAnimation(self, b"value", self)
        self.animacion.setDuration(220)
        self.animacion.setEasingCurve(QEasingCurve.Linear)
        self.valueChanged.connect(lambda valor: self.setFormat(f"{valor / 100:.1f}%"))
        self.reiniciar()

    def reiniciar(self, porcentaje=0):
        """Detiene la animación anterior y fija el porcentaje inicial de otra tarea."""
        self.animacion.stop()
        self.objetivo = max(0.0, min(100.0, float(porcentaje)))
        self.setValue(round(self.objetivo * 100))

    def establecer(self, porcentaje):
        """Anima hasta un porcentaje confirmado que nunca retrocede dentro de la misma tarea."""
        objetivo = max(self.objetivo, min(100.0, float(porcentaje)))
        if objetivo == self.objetivo:
            return
        self.objetivo = objetivo
        self.animacion.stop()
        self.animacion.setStartValue(self.value())
        self.animacion.setEndValue(round(objetivo * 100))
        self.animacion.start()
