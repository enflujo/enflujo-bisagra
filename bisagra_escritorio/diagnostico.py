"""Información de compatibilidad compartible sin rutas ni datos del proyecto."""

import json
import os
import platform
import sys
from pathlib import Path

from bisagra import __version__


def recopilar():
    """Describe sistema, dependencias y CPU sin identificar al usuario."""
    import cv2
    import numpy
    import PIL
    import PySide6
    import rawpy
    import tifffile
    from PySide6.QtCore import qVersion

    return {
        "bisagra": __version__,
        "sistema": platform.system(),
        "version_sistema": platform.release(),
        "macos": platform.mac_ver()[0],
        "arquitectura": platform.machine(),
        "python": platform.python_version(),
        "nucleos_logicos": os.cpu_count(),
        "congelada": bool(getattr(sys, "frozen", False)),
        "bibliotecas": {
            "opencv": cv2.__version__,
            "numpy": numpy.__version__,
            "pillow": PIL.__version__,
            "pyside6": PySide6.__version__,
            "qt": qVersion(),
            "libraw": list(rawpy.libraw_version),
            "rawpy": rawpy.__version__,
            "tifffile": tifffile.__version__,
        },
    }


def guardar(ruta):
    """Escribe un diagnóstico sin nombres de originales, rutas ni preferencias."""
    Path(ruta).write_text(json.dumps(recopilar(), ensure_ascii=False, indent=2), encoding="utf-8")
