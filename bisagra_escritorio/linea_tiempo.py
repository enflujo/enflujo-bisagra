"""Mapa de estados por fotograma; los huecos grises representan cuadros sin medir."""

from PySide6.QtCore import QEvent, QPointF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import QWidget

from .revision import estado_revision

COLORES = {
    "unmeasured": "#38454e",
    "accepted": "#c4d6cd",
    "warning": "#efbf58",
    "review": "#ef6d6d",
    "approve": "#c4d6cd",
    "manual": "#c4d6cd",
    "keep": "#c4d6cd",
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
    busqueda_iniciada = Signal()
    busqueda_terminada = Signal()

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(90)
        self.setAccessibleName("Línea de tiempo")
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
        self._buscando = False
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
        self.setAccessibleDescription(
            f"Fotograma {ordinal}. Flechas: navegar. Alt y flechas: inicio del tramo; Alt, Mayús y flechas: fin."
        )
        self.update()

    def ordinal(self, x):
        return self.start + min(
            self.cantidad - 1, max(0, int(x / max(1, self.width()) * self.cantidad))
        )

    def objetivo(self, x):
        """La búsqueda es temporal; Siguiente pendiente navega por prioridad."""
        return self.ordinal(x)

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
                if estado in ("review", "warning"):
                    barra.fillRect(
                        x,
                        0,
                        max(2, round(w / self.cantidad)),
                        5,
                        QColor("#8b2424" if estado == "review" else "#785300"),
                    )
                elif estado == "exclude":
                    barra.setPen(QColor("#433052"))
                    barra.drawLine(x, 25, x + max(3, round(w / self.cantidad)), 7)
            barra.end()
        p.drawPixmap(0, 16, self._bar)
        izquierda = self.posicion(self.inicio_tramo)
        derecha = self.posicion(self.fin_tramo)
        p.fillRect(0, 16, izquierda, 32, QColor(0, 0, 0, 100))
        p.fillRect(derecha + 1, 16, max(0, w - derecha - 1), 32, QColor(0, 0, 0, 100))
        for x, inicio in ((izquierda, True), (derecha, False)):
            color = QColor("#45433f" if self.tramo_editable else "#88847b")
            p.setPen(QPen(color, 2))
            p.drawLine(x, 4, x, 49)
            p.fillRect(
                max(0, min(w - 10, x if inicio else x - 10)),
                2,
                10,
                9,
                color,
            )
        if self.current is not None:
            x = max(5, min(w - 6, self.posicion(self.current)))
            p.setPen(QPen(QColor("#242322"), 4))
            p.drawLine(x, 14, x, 49)
            p.setPen(QPen(QColor("#ffffff"), 2))
            p.drawLine(x, 14, x, 49)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#242322"))
            p.drawPolygon(QPolygonF([QPointF(x - 5, 8), QPointF(x + 5, 8), QPointF(x, 16)]))
        if self.hasFocus():
            p.setPen(QPen(QColor("#242322"), 2, Qt.DotLine))
            p.setBrush(Qt.NoBrush)
            p.drawRect(1, 1, w - 3, 49)
        p.setPen(QColor("#242322"))
        p.drawText(0, 65, f"Inicio: {self.inicio_tramo}")
        texto = f"Fin: {self.fin_tramo}"
        p.drawText(max(0, w - p.fontMetrics().horizontalAdvance(texto)), 65, texto)
        p.drawText(
            0,
            84,
            (f"Fotograma {self.current} · " if self.current is not None else "")
            + f"{self.fin_tramo - self.inicio_tramo + 1:,} fotogramas en el tramo",
        )

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.setFocus()
            x = event.position().x()
            distancias = [
                (abs(x - self.posicion(self.inicio_tramo)), "inicio"),
                (abs(x - self.posicion(self.fin_tramo)), "fin"),
            ]
            distancia, limite = min(distancias)
            if distancias[0][0] == distancias[1][0]:
                limite = "inicio" if event.position().y() < 7 else "fin"
            if self.tramo_editable and distancia <= 12 and event.position().y() <= 12:
                self._arrastrando = limite
                self.setFocus()
                event.accept()
                return
            self._buscando = True
            self.busqueda_iniciada.emit()
            self.fotograma_elegido.emit(self.objetivo(x))
            event.accept()

    def mouseMoveEvent(self, event):
        if self._buscando:
            self.fotograma_elegido.emit(self.objetivo(event.position().x()))
            event.accept()
            return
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
        self.setToolTip(
            f"Índice original {i}: {etiquetas[estado]}\nArrastra sobre el mapa para buscar; las asas superiores delimitan el tramo."
        )

    def mouseReleaseEvent(self, event):
        if self._buscando and event.button() == Qt.LeftButton:
            self.fotograma_elegido.emit(self.objetivo(event.position().x()))
            self._buscando = False
            self.busqueda_terminada.emit()
            event.accept()
            return
        if self._arrastrando:
            self.mover_limite(self._arrastrando, self.ordinal(event.position().x()))
            self._arrastrando = None
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        if (
            self.tramo_editable
            and event.modifiers() & Qt.AltModifier
            and event.key() in (Qt.Key_Left, Qt.Key_Right)
        ):
            limite = "fin" if event.modifiers() & Qt.ShiftModifier else "inicio"
            valor = self.fin_tramo if limite == "fin" else self.inicio_tramo
            self.mover_limite(limite, valor + (-1 if event.key() == Qt.Key_Left else 1))
            event.accept()
            return
        if event.key() in (Qt.Key_Left, Qt.Key_Right, Qt.Key_Home, Qt.Key_End):
            objetivo = self.current if self.current is not None else self.inicio_tramo
            objetivo += -1 if event.key() == Qt.Key_Left else 1
            if event.key() == Qt.Key_Home:
                objetivo = self.inicio_tramo
            elif event.key() == Qt.Key_End:
                objetivo = self.fin_tramo
            self.fotograma_elegido.emit(max(self.inicio_tramo, min(objetivo, self.fin_tramo)))
            event.accept()
            return
        super().keyPressEvent(event)

    def event(self, event):
        if event.type() == QEvent.ShortcutOverride and event.key() in (
            Qt.Key_Left,
            Qt.Key_Right,
            Qt.Key_Home,
            Qt.Key_End,
        ):
            event.accept()
            return True
        return super().event(event)
