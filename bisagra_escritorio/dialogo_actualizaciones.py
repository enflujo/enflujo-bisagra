"""Versión visible y actualización con progreso sin abandonar bisagra."""

import sys
import threading
import time
from pathlib import Path

from PySide6.QtCore import QObject, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFileDialog,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
)

from bisagra import __version__

from . import actualizaciones, preferencias


class Tarea(QThread):
    """Mantiene las operaciones de red y disco fuera del hilo de la interfaz."""

    progreso = Signal(int, str)

    def __init__(self, funcion, parent):
        super().__init__(parent)
        self.funcion = funcion
        self.cancelar = threading.Event()
        self.resultado = None
        self.error = None

    def run(self):
        try:
            self.resultado = self.funcion(self.progreso.emit, self.cancelar)
        except Exception as error:
            self.error = str(error)


class Dialogo(QDialog):
    """Conserva la ventana abierta mientras termina una operación de actualización."""

    def reject(self):
        if self.parent().actualizaciones.ocupado():
            self.parent().actualizaciones.tarea.cancelar.set()
            return
        super().reject()

    def closeEvent(self, evento):
        if self.parent().actualizaciones.ocupado():
            self.parent().actualizaciones.tarea.cancelar.set()
            evento.ignore()
        else:
            evento.accept()


class Actualizaciones(QObject):
    """Coordina comprobaciones voluntarias, avisos y el reinicio para instalar."""

    def __init__(self, ventana):
        super().__init__(ventana)
        self.ventana = ventana
        self.tarea = None
        self.publicacion = None
        self.plan = None
        self.dialogo = Dialogo(ventana)
        self.dialogo.setWindowTitle("Acerca de bisagra y actualizaciones")
        self.dialogo.setMinimumWidth(440)
        contenido = QVBoxLayout(self.dialogo)
        contenido.addWidget(QLabel(f"bisagra · Versión instalada: {__version__}"))
        self.estado = QLabel("Busca una nueva versión para este computador.")
        self.estado.setWordWrap(True)
        contenido.addWidget(self.estado)
        self.barra = QProgressBar()
        self.barra.hide()
        contenido.addWidget(self.barra)
        self.automaticas = QCheckBox("Buscar actualizaciones automáticamente")
        self.automaticas.setChecked(
            preferencias.ajustes().value("actualizaciones/automaticas", True, type=bool)
        )
        self.automaticas.toggled.connect(
            lambda valor: preferencias.ajustes().setValue("actualizaciones/automaticas", valor)
        )
        contenido.addWidget(self.automaticas)
        self.buscar = QPushButton("Buscar actualizaciones")
        self.buscar.clicked.connect(lambda: self.comprobar(False))
        contenido.addWidget(self.buscar)
        self.instalar = QPushButton("Descargar actualización")
        self.instalar.clicked.connect(self.descargar)
        self.instalar.hide()
        contenido.addWidget(self.instalar)
        self.cambios = QPushButton("Ver cambios en GitHub")
        self.cambios.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl(self.publicacion["cambios"]))
        )
        self.cambios.hide()
        contenido.addWidget(self.cambios)
        self.cerrar = QPushButton("Cerrar")
        self.cerrar.clicked.connect(self.dialogo.reject)
        contenido.addWidget(self.cerrar)
        self.menu = ventana.menuBar().addMenu("Ayuda")
        self.accion_menu = self.menu.menuAction()
        self.menu.addAction("Acerca de bisagra…", self.mostrar)
        self.accion = self.menu.addAction("Buscar actualizaciones…", self.abrir_busqueda)
        self.menu.addAction("Guardar diagnóstico de compatibilidad…", self.guardar_diagnostico)

    def guardar_diagnostico(self):
        """Permite adjuntar datos del equipo al informar una prueba o un fallo."""
        from .diagnostico import guardar

        ruta, _ = QFileDialog.getSaveFileName(
            self.ventana,
            "Guardar diagnóstico de compatibilidad",
            "bisagra-diagnostico.json",
            "JSON (*.json)",
        )
        if ruta:
            try:
                guardar(ruta)
            except OSError as error:
                QMessageBox.warning(self.ventana, "No se pudo guardar", str(error))

    def ocupado(self):
        """Indica si cerrar destruiría una tarea aún activa."""
        return self.tarea is not None

    def mostrar(self):
        """Muestra la versión y el último estado conocido."""
        self.dialogo.show()
        self.dialogo.raise_()
        self.dialogo.activateWindow()

    def abrir_busqueda(self):
        """Abre el panel y consulta una publicación nueva."""
        self.mostrar()
        self.comprobar(False)

    def iniciar(self):
        """Comprueba una vez al día en las aplicaciones distribuidas."""
        import sys

        if getattr(sys, "frozen", False):
            self.reloj = QTimer(self)
            self.reloj.setInterval(60 * 60 * 1000)
            self.reloj.timeout.connect(self.comprobar_automatica)
            self.reloj.start()
            QTimer.singleShot(5000, self.comprobar_automatica)

    def comprobar_automatica(self):
        """Respeta la preferencia y el intervalo también durante sesiones prolongadas."""
        ultima = preferencias.ajustes().value("actualizaciones/ultima_consulta", 0, type=float)
        if self.automaticas.isChecked() and time.time() - ultima >= 86400:
            self.comprobar(True)

    def ejecutar(self, funcion, terminado):
        """Retiene el trabajador hasta que haya terminado realmente."""
        self.buscar.setEnabled(False)
        self.instalar.setEnabled(False)
        self.cerrar.setText("Cancelar")
        self.tarea = Tarea(funcion, self)
        self.tarea.progreso.connect(self.progreso)
        self.tarea.finished.connect(lambda: self.terminar(terminado))
        self.tarea.start()

    def progreso(self, valor, mensaje):
        """Presenta avance de descarga o preparación."""
        self.barra.setRange(0, 100)
        self.barra.setValue(valor)
        self.estado.setText(mensaje)

    def terminar(self, terminado):
        """Entrega el resultado en el hilo de Qt y libera el trabajador."""
        tarea = self.tarea
        self.tarea = None
        self.buscar.setEnabled(self.plan is None)
        self.instalar.setEnabled(True)
        self.cerrar.setText("Cerrar")
        self.barra.hide()
        terminado(tarea.resultado, tarea.error)
        tarea.deleteLater()

    def comprobar(self, silenciosa=False):
        """Consulta sin bloquear; los fallos automáticos no interrumpen el trabajo."""
        if self.ocupado() or self.plan:
            return
        self.estado.setText("Buscando actualizaciones…")
        self.instalar.hide()
        self.cambios.hide()
        self.ejecutar(
            lambda p, c: actualizaciones.consultar(),
            lambda resultado, error: self.consultada(resultado, error, silenciosa),
        )

    def consultada(self, publicacion, error, silenciosa):
        """Anuncia únicamente publicaciones listas para el sistema actual."""
        if error:
            self.estado.setText(f"No se pudo buscar una actualización. Puedes reintentar.\n{error}")
            return
        preferencias.ajustes().setValue("actualizaciones/ultima_consulta", time.time())
        self.publicacion = publicacion
        if not publicacion:
            self.estado.setText("Tienes la versión más reciente disponible para este computador.")
            return
        self.estado.setText(
            f"Hay una nueva versión: {publicacion['version']}. "
            + (
                "Descarga e instala el Flatpak; guarda tu proyecto y cierra bisagra antes de instalar."
                if sys.platform == "linux"
                else "Puedes descargarla aquí y reiniciar bisagra para instalarla."
            )
        )
        self.accion.setText(f"Actualizar a {publicacion['version']}…")
        self.instalar.setText("Descargar actualización")
        self.instalar.show()
        self.cambios.show()
        if not silenciosa or not self.dialogo.isVisible():
            self.mostrar()

    def descargar(self):
        """Prepara el paquete sin cerrar la sesión actual."""
        if sys.platform == "linux" and self.publicacion:
            QDesktopServices.openUrl(QUrl(self.publicacion["url"]))
            return
        if self.plan:
            self.reiniciar()
            return
        try:
            actualizaciones.instalacion()
        except ValueError as error:
            self.estado.setText(str(error))
            return
        self.barra.show()
        self.barra.setRange(0, 0)
        self.ejecutar(lambda p, c: actualizaciones.preparar(self.publicacion, p, c), self.preparada)

    def preparada(self, plan, error):
        """Ofrece el reinicio cuando la descarga ya está verificada."""
        if error:
            self.estado.setText(f"No se pudo preparar la actualización: {error}")
            return
        self.plan = plan
        self.buscar.setEnabled(False)
        self.instalar.setText("Reiniciar e instalar")
        self.estado.setText(
            "La actualización está lista. Al reiniciar guardaremos tu proyecto "
            "y conservaremos una copia de la aplicación anterior."
        )

    def reiniciar(self):
        """Guarda el proyecto y autoriza el reemplazo solo después de aceptar el cierre."""
        ventana = self.ventana
        if ventana.trabajador and ventana.trabajador.isRunning():
            self.estado.setText("Espera a que termine el trabajo o páusalo antes de actualizar.")
            return
        respuesta = QMessageBox.question(
            self.dialogo,
            "Instalar actualización",
            "bisagra se cerrará para instalar la actualización y volverá a abrirse. ¿Continuar?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if respuesta != QMessageBox.Yes:
            return
        if ventana.fuente.text() or ventana.trabajo_activo or ventana._ruta_proyecto:
            if not ventana.guardar_proyecto():
                self.estado.setText("Guarda el proyecto para poder reiniciar sin perder tu sesión.")
                return
        try:
            self.plan["proyecto"] = ventana._ruta_proyecto
            ayudante = actualizaciones.lanzar(self.plan)
        except Exception as error:
            self.estado.setText(f"No se pudo iniciar la instalación: {error}")
            return
        self.dialogo.hide()
        if ventana.close():
            (Path(self.plan["trabajo"]) / "instalar").touch()
        else:
            ayudante.terminate()
            self.estado.setText(
                "bisagra está terminando una tarea. Vuelve a pulsar Reiniciar e instalar."
            )
            self.mostrar()
