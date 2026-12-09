"""Visor y edición directa de referencias en coordenadas de imagen."""

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QCursor, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QGraphicsScene, QGraphicsView


class VisorFuente(QGraphicsView):
    """Edita zonas físicas normalizadas con dibujo, selección, zoom y paneo."""

    region_elegida = Signal(object)
    region_modificada = Signal(int, object)
    referencia_borrada = Signal(int)

    def __init__(self):
        super().__init__()
        self.setScene(QGraphicsScene(self))
        self.setMinimumSize(240, 180)
        self.setRenderHint(QPainter.SmoothPixmapTransform)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)
        self.imagen = None
        self.ajustado = True
        self.editando = False
        self.regiones = []
        self.seleccion = -1
        self.gesto = None
        self.paneo = None
        self.setToolTip(
            "Arrastra para dibujar. Clic para seleccionar; arrastra el recuadro o sus esquinas para ajustar. Flechas: mover (Mayús: 10 píxeles). Suprimir: borrar. Rueda: zoom. Botón central o derecho: panear."
        )
        self.vaciar()

    def vaciar(
        self,
        mensaje="Carga una secuencia, elige un fotograma limpio y dibuja o detecta sus referencias.",
    ):
        self.scene().clear()
        self.imagen = None
        self.regiones = []
        self.seleccion = -1
        self.gesto = None
        self.paneo = None
        self.scene().addText(mensaje).setTextWidth(300)
        self.actualizar_cursor()

    def mostrar(self, imagen):
        self.scene().clear()
        self.imagen = imagen
        self.regiones = []
        self.seleccion = -1
        self.gesto = None
        self.scene().addPixmap(QPixmap.fromImage(imagen))
        self.setSceneRect(QRectF(imagen.rect()))
        self.ajustar()
        self.actualizar_cursor()

    def establecer_regiones(self, regiones, seleccion=None):
        """Convierte zonas normalizadas en recuadros del visor y conserva una selección válida."""
        self.regiones = (
            [
                QRectF(
                    x0 * self.imagen.width(),
                    y0 * self.imagen.height(),
                    (x1 - x0) * self.imagen.width(),
                    (y1 - y0) * self.imagen.height(),
                )
                for x0, y0, x1, y1 in regiones
            ]
            if self.imagen
            else []
        )
        if seleccion is not None:
            self.seleccion = seleccion
        if self.seleccion >= len(self.regiones):
            self.seleccion = -1
        self.gesto = None
        self.viewport().update()
        self.actualizar_cursor()

    def ajustar(self):
        if self.imagen:
            self.fitInView(self.sceneRect(), Qt.KeepAspectRatio)
        self.ajustado = True
        self.actualizar_cursor()

    def editar(self, activo):
        self.editando = activo
        self.actualizar_cursor()

    def objetivo(self, punto):
        """Los cursores y los gestos comparten exactamente las mismas zonas."""
        if self.seleccion >= 0:
            margen = 8 / self.transform().m11()
            for i, esquina in enumerate(self.esquinas(self.regiones[self.seleccion])):
                if (punto - esquina).manhattanLength() <= margen:
                    return "esquina", i
        for i in reversed(range(len(self.regiones))):
            if self.regiones[i].contains(punto):
                return "mover", i
        return ("dibujar", None) if self.sceneRect().contains(punto) else (None, None)

    def actualizar_cursor(self, posicion=None):
        if self.paneo is not None:
            self.viewport().setCursor(Qt.ClosedHandCursor)
            return
        cursor = Qt.ArrowCursor
        if self.editando and self.imagen:
            if self.gesto:
                tipo = self.gesto[0]
                indice = self.gesto[3] if tipo == "esquina" else None
            else:
                if posicion is None:
                    posicion = self.viewport().mapFromGlobal(QCursor.pos())
                tipo, indice = self.objetivo(self.mapToScene(posicion))
            if tipo == "esquina":
                cursor = Qt.SizeFDiagCursor if indice % 2 == 0 else Qt.SizeBDiagCursor
            elif tipo == "mover":
                cursor = Qt.SizeAllCursor
            elif tipo == "dibujar":
                cursor = Qt.CrossCursor
        self.viewport().setCursor(cursor)

    def normalizada(self, rect):
        """Devuelve los extremos del recuadro relativos al tamaño de la imagen."""
        return [
            rect.left() / self.imagen.width(),
            rect.top() / self.imagen.height(),
            rect.right() / self.imagen.width(),
            rect.bottom() / self.imagen.height(),
        ]

    def esquinas(self, rect):
        return [rect.topLeft(), rect.topRight(), rect.bottomRight(), rect.bottomLeft()]

    def drawForeground(self, painter, rect):
        super().drawForeground(painter, rect)
        regiones = list(self.regiones)
        if self.gesto and self.gesto[0] == "dibujar":
            regiones.append(self.borrador)
        for i, zona in enumerate(regiones):
            seleccionada = i == self.seleccion
            color = QColor("#ffd166" if seleccionada else "#6ef0be")
            pen = QPen(color, 2)
            pen.setCosmetic(True)
            painter.setPen(pen)
            painter.setBrush(QColor(255, 209, 102, 28) if seleccionada else Qt.NoBrush)
            painter.drawRect(zona)
            if seleccionada and self.editando:
                lado = 8 / self.transform().m11()
                painter.setBrush(color)
                for punto in self.esquinas(zona):
                    painter.drawRect(QRectF(punto.x() - lado / 2, punto.y() - lado / 2, lado, lado))

    def wheelEvent(self, evento):
        if self.imagen:
            escala = 1.2 if evento.angleDelta().y() > 0 else 1 / 1.2
            if 0.05 < self.transform().m11() * escala < 20:
                self.scale(escala, escala)
            self.ajustado = False
            self.actualizar_cursor(evento.position().toPoint())
        evento.accept()

    def resizeEvent(self, evento):
        super().resizeEvent(evento)
        if self.ajustado:
            self.ajustar()

    def mousePressEvent(self, evento):
        self.setFocus()
        if self.imagen and evento.button() in (Qt.MiddleButton, Qt.RightButton):
            self.paneo = evento.position()
            self.actualizar_cursor()
            evento.accept()
            return
        if self.editando and self.imagen and evento.button() == Qt.LeftButton:
            punto = self.mapToScene(evento.position().toPoint())
            tipo, indice = self.objetivo(punto)
            if tipo == "esquina":
                self.gesto = ("esquina", punto, QRectF(self.regiones[self.seleccion]), indice)
                self.actualizar_cursor()
                return
            if tipo == "mover":
                self.seleccion = indice
                self.gesto = ("mover", punto, QRectF(self.regiones[indice]))
                self.actualizar_cursor()
                self.viewport().update()
                return
            self.seleccion = -1
            if self.sceneRect().contains(punto):
                self.gesto = ("dibujar", punto)
                self.borrador = QRectF(punto, punto)
            self.actualizar_cursor(evento.position().toPoint())
            self.viewport().update()
            return
        super().mousePressEvent(evento)

    def trasladar(self, zona, delta):
        """Desplaza una región manteniéndola dentro de los límites de la imagen."""
        limites = self.sceneRect()
        dx = max(limites.left() - zona.left(), min(delta.x(), limites.right() - zona.right()))
        dy = max(limites.top() - zona.top(), min(delta.y(), limites.bottom() - zona.bottom()))
        return zona.translated(dx, dy)

    def mouseMoveEvent(self, evento):
        if self.paneo is not None:
            delta = evento.position() - self.paneo
            self.paneo = evento.position()
            self.horizontalScrollBar().setValue(
                self.horizontalScrollBar().value() - round(delta.x())
            )
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - round(delta.y()))
            evento.accept()
            return
        if self.gesto:
            punto = self.mapToScene(evento.position().toPoint())
            tipo, origen, *datos = self.gesto
            if tipo == "dibujar":
                self.borrador = QRectF(origen, punto).normalized().intersected(self.sceneRect())
            elif tipo == "mover":
                self.regiones[self.seleccion] = self.trasladar(datos[0], punto - origen)
            else:
                opuesta = self.esquinas(datos[0])[(datos[1] + 2) % 4]
                zona = QRectF(opuesta, punto).normalized().intersected(self.sceneRect())
                if min(zona.width(), zona.height()) >= 16:
                    self.regiones[self.seleccion] = zona
            self.viewport().update()
            return
        super().mouseMoveEvent(evento)
        self.actualizar_cursor(evento.position().toPoint())

    def mouseReleaseEvent(self, evento):
        if self.paneo is not None and evento.button() in (Qt.MiddleButton, Qt.RightButton):
            self.paneo = None
            self.actualizar_cursor(evento.position().toPoint())
            evento.accept()
            return
        if self.gesto and evento.button() == Qt.LeftButton:
            gesto = self.gesto
            self.gesto = None
            if gesto[0] == "dibujar":
                if min(self.borrador.width(), self.borrador.height()) >= 16:
                    self.region_elegida.emit(self.normalizada(self.borrador))
            elif self.regiones[self.seleccion] != gesto[2]:
                self.region_modificada.emit(
                    self.seleccion, self.normalizada(self.regiones[self.seleccion])
                )
            self.actualizar_cursor(evento.position().toPoint())
            self.viewport().update()
            return
        super().mouseReleaseEvent(evento)

    def keyPressEvent(self, evento):
        if self.editando and self.seleccion >= 0:
            if evento.key() in (Qt.Key_Delete, Qt.Key_Backspace):
                self.referencia_borrada.emit(self.seleccion)
                evento.accept()
                return
            pasos = {
                Qt.Key_Left: (-1, 0),
                Qt.Key_Right: (1, 0),
                Qt.Key_Up: (0, -1),
                Qt.Key_Down: (0, 1),
            }
            if evento.key() in pasos:
                dx, dy = pasos[evento.key()]
                paso = 10 if evento.modifiers() & Qt.ShiftModifier else 1
                anterior = self.regiones[self.seleccion]
                zona = self.trasladar(anterior, QPointF(dx * paso, dy * paso))
                if zona != anterior:
                    self.regiones[self.seleccion] = zona
                    self.viewport().update()
                    self.region_modificada.emit(self.seleccion, self.normalizada(zona))
                    self.actualizar_cursor()
                evento.accept()
                return
        super().keyPressEvent(evento)

    def contextMenuEvent(self, evento):
        evento.accept()
