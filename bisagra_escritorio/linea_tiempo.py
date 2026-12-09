"""Mapa de estados por fotograma; los huecos grises representan cuadros sin medir."""

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QWidget

from .revision import estado_revision

COLORES = {
    "unmeasured": "#38454e",
    "accepted": "#62cba4",
    "warning": "#efbf58",
    "review": "#ef6d6d",
    "approve": "#73b7f0",
    "manual": "#73b7f0",
    "keep": "#da9855",
    "exclude": "#a787cc",
}
PRIORIDADES = {
    "unmeasured": 0,
    "accepted": 1,
    "approve": 2,
    "manual": 2,
    "keep": 3,
    "warning": 4,
    "exclude": 5,
    "review": 6,
}


class LineaTiempo(QWidget):
    """Representa calidad, selección y límites del tramo sobre ordinales originales."""

    fotograma_elegido = Signal(int)
    tramo_cambiado = Signal(int, int)

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(80)
        self.start = 0
        self.cantidad = 1
        self.states = {}
        self.current = None
        self._columns = {}
        self._bar = None
        self.setMouseTracking(True)
        self.inicio_tramo = 0
        self.fin_tramo = 0
        self.tramo_editable = False
        self._arrastrando = None
        self.setFocusPolicy(Qt.StrongFocus)

    def establecer_tramo(self, inicio, fin, editable=True):
        self.inicio_tramo = max(self.start, min(inicio, self.start + self.cantidad - 1))
        self.fin_tramo = max(self.inicio_tramo, min(fin, self.start + self.cantidad - 1))
        self.tramo_editable = editable
        self.update()

    def posicion(self, ordinal):
        return round((ordinal - self.start) / max(1, self.cantidad - 1) * max(1, self.width() - 1))

    def mover_limite(self, limite, ordinal):
        """Limita el extremo del tramo al intervalo disponible y emite sus dos ordinales."""
        ordinal = max(self.start, min(ordinal, self.start + self.cantidad - 1))
        if limite == "inicio":
            self.inicio_tramo = min(ordinal, self.fin_tramo)
        else:
            self.fin_tramo = max(ordinal, self.inicio_tramo)
        self.update()
        self.tramo_cambiado.emit(self.inicio_tramo, self.fin_tramo)

    def establecer_filas(self, inicio, cantidad, filas):
        """Actualiza estados por ordinal e invalida únicamente el dibujo de la barra."""
        self.start = inicio
        self.cantidad = max(1, cantidad)
        self.states = {r["ordinal"]: estado_revision(r) for r in filas}
        self._columns = {}
        self._bar = None
        self.update()
        self.establecer_tramo(self.inicio_tramo, self.fin_tramo, self.tramo_editable)

    def establecer_actual(self, ordinal):
        self.current = ordinal
        self.update()

    def ordinal(self, x):
        return self.start + min(
            self.cantidad - 1, max(0, int(x / max(1, self.width()) * self.cantidad))
        )

    def objetivo(self, x):
        """Devuelve el ordinal representado en una columna, priorizando estados de revisión."""
        return self._columns.get(int(x), (None, self.ordinal(x)))[1]

    def paintEvent(self, event):
        p = QPainter(self)
        w = self.width()
        if self._bar is None or self._bar.width() != w:
            self._bar = QPixmap(w, 32)
            self._bar.fill(QColor(COLORES["unmeasured"]))
            columnas = {}
            for ordinal, estado in self.states.items():
                x = min(w - 1, max(0, int((ordinal - self.start) / self.cantidad * w)))
                if x not in columnas or PRIORIDADES[estado] > PRIORIDADES[columnas[x][0]]:
                    columnas[x] = (estado, ordinal)
            self._columns = columnas
            barra = QPainter(self._bar)
            for x, (estado, _) in columnas.items():
                barra.fillRect(x, 0, max(1, round(w / self.cantidad)), 32, QColor(COLORES[estado]))
            barra.end()
        p.drawPixmap(0, 0, self._bar)
        izquierda = self.posicion(self.inicio_tramo)
        derecha = self.posicion(self.fin_tramo)
        p.fillRect(0, 0, izquierda, 32, QColor(0, 0, 0, 125))
        p.fillRect(derecha + 1, 0, max(0, w - derecha - 1), 32, QColor(0, 0, 0, 125))
        for x in (izquierda, derecha):
            p.fillRect(
                max(0, min(w - 8, x - 4)),
                0,
                8,
                40,
                QColor("#4a46ce" if self.tramo_editable else "#88847b"),
            )
        if self.current is not None:
            x = round((self.current - self.start) / self.cantidad * w)
            p.setPen(QPen(QColor("#ffffff"), 2))
            p.drawLine(x, 0, x, 34)
        p.setPen(QColor("#242322"))
        p.drawText(0, 55, f"Inicio: {self.inicio_tramo}")
        texto = f"Fin: {self.fin_tramo}"
        p.drawText(max(0, w - p.fontMetrics().horizontalAdvance(texto)), 55, texto)
        p.drawText(
            0,
            74,
            f"{self.fin_tramo - self.inicio_tramo + 1:,} fotogramas"
            + (" · Arrastra las barras para elegir el tramo" if self.tramo_editable else ""),
        )

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            x = event.position().x()
            distancias = [
                (abs(x - self.posicion(self.inicio_tramo)), "inicio"),
                (abs(x - self.posicion(self.fin_tramo)), "fin"),
            ]
            distancia, limite = min(distancias)
            if distancias[0][0] == distancias[1][0]:
                limite = "inicio" if event.position().y() < 16 else "fin"
            if self.tramo_editable and distancia <= 12:
                self._arrastrando = limite
                self.setFocus()
                event.accept()
                return
            self.fotograma_elegido.emit(self.objetivo(x))

    def mouseMoveEvent(self, event):
        if self._arrastrando:
            self.mover_limite(self._arrastrando, self.ordinal(event.position().x()))
            event.accept()
            return
        i = self.objetivo(event.position().x())
        estado = self.states.get(i, "unmeasured")
        etiquetas = {
            "unmeasured": "Aún sin medir",
            "accepted": "Estabilización aceptada",
            "warning": "Aviso pendiente",
            "review": "Sin corrección válida",
            "approve": "Aprobado visualmente",
            "manual": "Corrección manual",
            "keep": "Conservar sin estabilizar",
            "exclude": "Excluido de vídeo",
        }
        self.setToolTip(f"Índice original {i}: {etiquetas[estado]}")

    def mouseReleaseEvent(self, event):
        if self._arrastrando:
            self.mover_limite(self._arrastrando, self.ordinal(event.position().x()))
            self._arrastrando = None
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        if self.tramo_editable and event.key() in (Qt.Key_Left, Qt.Key_Right):
            limite = "fin" if event.modifiers() & Qt.ShiftModifier else "inicio"
            valor = self.fin_tramo if limite == "fin" else self.inicio_tramo
            self.mover_limite(limite, valor + (-1 if event.key() == Qt.Key_Left else 1))
            event.accept()
            return
        super().keyPressEvent(event)

    def event(self, event):
        if (
            event.type() == QEvent.ShortcutOverride
            and self.tramo_editable
            and event.key() in (Qt.Key_Left, Qt.Key_Right)
        ):
            event.accept()
            return True
        return super().event(event)
