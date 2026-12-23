"""Configura FFmpeg para esta aplicación sin modificar el PATH del sistema."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

from . import preferencias

_ruta_original = os.environ.get("PATH", "")


def detener_proceso(proceso):
    """Detiene el codificador, incluidos lanzadores intermedios en Windows."""
    if proceso.poll() is not None:
        return
    if sys.platform == "win32" and isinstance(proceso.pid, int):
        # Un shim puede crear un FFmpeg hijo que conserva la tubería y el archivo.
        # Detener solo el padre deja el cierre bloqueado y el parcial abierto.
        comando = Path(os.environ["SystemRoot"]) / "System32/taskkill.exe"
        try:
            subprocess.run(
                [str(comando), "/PID", str(proceso.pid), "/T", "/F"],
                capture_output=True,
                timeout=10,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except (OSError, subprocess.TimeoutExpired):
            pass
    if proceso.poll() is None:
        proceso.kill()


def incluida():
    """Devuelve la pareja distribuida; un paquete incompleto nunca usa la del sistema."""
    if not getattr(sys, "frozen", False):
        return None
    try:
        return pareja(Path(sys._MEIPASS) / "video/bin")
    except ValueError as error:
        raise ValueError(
            "Faltan las herramientas de video incluidas en bisagra. "
            "Vuelve a extraer o instalar el paquete completo."
        ) from error


def ejecutable(nombre):
    """Usa siempre la copia distribuida en la aplicación autónoma."""
    if nombre not in ("ffmpeg", "ffprobe"):
        raise ValueError("Herramienta de video desconocida.")
    carpeta = incluida()
    if carpeta is not None:
        return str(carpeta / (nombre + (".exe" if os.name == "nt" else "")))
    return shutil.which(nombre)


def pareja(carpeta):
    """Busca FFmpeg y ffprobe juntos en la carpeta elegida o en su subcarpeta bin."""
    carpeta = Path(carpeta)
    extension = ".exe" if os.name == "nt" else ""
    for candidata in (carpeta, carpeta / "bin"):
        if all((candidata / (nombre + extension)).is_file() for nombre in ("ffmpeg", "ffprobe")):
            return candidata.resolve()
    raise ValueError(
        "No se encontraron FFmpeg y ffprobe juntos. Descomprime el paquete completo y elige el ejecutable de FFmpeg."
    )


def aplicar(carpeta):
    """Antepone la carpeta verificada al PATH de este proceso, sin cambiar el sistema."""
    ruta = pareja(carpeta)
    os.environ["PATH"] = str(ruta) + os.pathsep + _ruta_original
    return ruta


def restaurar():
    """Activa la copia incluida o, desde fuentes, la ubicación recordada."""
    os.environ["PATH"] = _ruta_original
    carpeta_incluida = incluida()
    if carpeta_incluida is not None:
        aplicar(carpeta_incluida)
        return
    carpeta = preferencias.ajustes().value("carpeta_ffmpeg", "")
    if carpeta:
        try:
            aplicar(carpeta)
        except ValueError:
            pass


def disponibles():
    """Indica si este proceso puede localizar tanto FFmpeg como ffprobe."""
    return bool(ejecutable("ffmpeg") and ejecutable("ffprobe"))


def guardar(carpeta):
    """Ejecuta ambas herramientas para comprobarlas y recuerda su carpeta si funcionan."""
    if incluida() is not None:
        raise ValueError("Esta entrega utiliza la versión de FFmpeg incluida con bisagra.")
    ruta = pareja(carpeta)
    extension = ".exe" if os.name == "nt" else ""
    for nombre in ("ffmpeg", "ffprobe"):
        prueba = subprocess.run(
            [str(ruta / (nombre + extension)), "-version"],
            capture_output=True,
            timeout=8,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if prueba.returncode or (nombre + " version").encode() not in prueba.stdout.lower():
            raise ValueError(
                f"No se pudo ejecutar {nombre}. Comprueba que el paquete esté completamente descomprimido."
            )
    aplicar(ruta)
    preferencias.ajustes().setValue("carpeta_ffmpeg", str(ruta))
    return ruta


def configurar(parent):
    """Abre el diálogo de selección de herramientas y devuelve si se aceptó su configuración."""
    if incluida() is not None:
        from PySide6.QtWidgets import QMessageBox

        QMessageBox.information(
            parent,
            "Funciones de video",
            "FFmpeg y ffprobe vienen incluidos con bisagra. Las funciones de video están preparadas.",
        )
        return True
    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QDesktopServices
    from PySide6.QtWidgets import QDialog, QFileDialog, QLabel, QPushButton, QVBoxLayout

    dialogo = QDialog(parent)
    dialogo.setWindowTitle("Preparar las funciones de video")
    dialogo.resize(570, 300)
    columna = QVBoxLayout(dialogo)
    windows = os.name == "nt"
    nombre = "ffmpeg.exe" if windows else "ffmpeg"
    sistema = "Windows" if windows else "Linux" if sys.platform == "linux" else "macOS"
    texto = QLabel(
        "La aplicación ya puede analizar y revisar imágenes. Para exportar video necesita FFmpeg y ffprobe. "
        "Este paso se hace una sola vez y no requiere instalar Python ni cambiar opciones del sistema.\n\n"
        f"1. Abre las descargas de FFmpeg y elige una compilación para {sistema}.\n"
        "2. Descarga y descomprime el paquete completo.\n"
        f"3. Pulsa «Elegir FFmpeg» y selecciona {nombre} dentro de la carpeta descomprimida."
    )
    texto.setWordWrap(True)
    columna.addWidget(texto)
    estado = QLabel(
        "Herramientas de video disponibles."
        if disponibles()
        else "Falta seleccionar las herramientas de video."
    )
    estado.setWordWrap(True)
    columna.addWidget(estado)
    descargar = QPushButton("Abrir descargas de FFmpeg…")
    enlace = "https://ffmpeg.org/download.html#" + (
        "build-windows" if windows else "build-linux" if sys.platform == "linux" else "build-mac"
    )
    descargar.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(enlace)))
    columna.addWidget(descargar)
    elegir = QPushButton("Elegir FFmpeg…")
    columna.addWidget(elegir)

    def seleccionar():
        archivo, _ = QFileDialog.getOpenFileName(
            dialogo, f"Selecciona {nombre}", str(Path.home()), "FFmpeg (ffmpeg.exe ffmpeg)"
        )
        if not archivo:
            return
        try:
            guardar(Path(archivo).parent)
        except (ValueError, OSError, subprocess.SubprocessError) as error:
            estado.setText(str(error))
            return
        dialogo.accept()

    elegir.clicked.connect(seleccionar)
    cerrar = QPushButton("Listo" if disponibles() else "Más tarde")
    cerrar.clicked.connect(dialogo.reject)
    columna.addWidget(cerrar)
    return dialogo.exec() == QDialog.Accepted
