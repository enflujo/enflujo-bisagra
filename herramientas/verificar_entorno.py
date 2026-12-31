"""Comprueba las bibliotecas nativas de escritorio antes de compilar o probar."""

import json
import os
import subprocess
import sys
from pathlib import Path

from .auditar_binarios import auditar


def comprobar_opencv_macos(carpeta, informe):
    """Audita OpenCV y sus dylib incluidas antes de compilar FFmpeg y empaquetar."""
    resultado = auditar(carpeta, sistema="darwin")
    informe = Path(informe)
    informe.parent.mkdir(parents=True, exist_ok=True)
    informe.write_text(json.dumps(resultado, indent=2), encoding="utf-8")


def comprobar_plugins_linux(carpeta):
    """Detecta dependencias ELF faltantes incluso si offscreen permite arrancar."""
    carpeta = Path(carpeta)
    xcb = carpeta / "platforms/libqxcb.so"
    if not xcb.is_file():
        raise RuntimeError("Falta el plugin de escritorio X11 de Qt.")
    bibliotecas = [
        xcb,
        *sorted((carpeta / "multimedia").glob("*.so")),
        *sorted((carpeta / "xcbglintegrations").glob("*.so")),
    ]
    errores = []
    entorno = os.environ.copy()
    entorno["LC_ALL"] = "C"
    for biblioteca in bibliotecas:
        resultado = subprocess.check_output(["ldd", str(biblioteca)], text=True, env=entorno)
        faltantes = [linea.strip() for linea in resultado.splitlines() if "=> not found" in linea]
        errores.extend(f"{biblioteca.name}: {linea}" for linea in faltantes)
    if errores:
        raise RuntimeError("Faltan bibliotecas nativas de Qt:\n" + "\n".join(errores))


def main():
    """Carga todos los módulos Qt utilizados y crea una aplicación sin pantalla."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    import cv2
    from PySide6.QtCore import QLibraryInfo, qVersion
    from PySide6.QtMultimedia import QMediaPlayer
    from PySide6.QtMultimediaWidgets import QVideoWidget
    from PySide6.QtSvg import QSvgRenderer
    from PySide6.QtWidgets import QApplication

    funciones = (
        "findTransformECCWithMask",
        "findTransformECC",
        "estimateAffinePartial2D",
        "imread",
        "imwrite",
        "warpAffine",
    )
    faltantes = [nombre for nombre in funciones if not callable(getattr(cv2, nombre, None))]
    if faltantes:
        raise RuntimeError("La compilación OpenCV no incluye: " + ", ".join(faltantes))
    if sys.platform == "darwin":
        comprobar_opencv_macos(
            Path(cv2.__file__).resolve().parent,
            Path(__file__).resolve().parents[1] / "results/publicacion/opencv_macos.json",
        )
    if sys.platform == "linux":
        comprobar_plugins_linux(QLibraryInfo.path(QLibraryInfo.PluginsPath))
    aplicacion = QApplication.instance() or QApplication(["bisagra-verificar-entorno"])
    reproductor = QMediaPlayer()
    visor = QVideoWidget()
    reproductor.setVideoOutput(visor)
    _svg = QSvgRenderer()
    print(f"Qt {qVersion()}: interfaz, SVG y multimedia cargados correctamente.")
    reproductor.setVideoOutput(None)
    visor.close()
    # Retener los objetos Qt hasta después de procesar los eventos de limpieza.
    aplicacion.processEvents()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
