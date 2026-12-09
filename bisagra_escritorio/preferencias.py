"""Historial local de proyectos y carpetas de trabajo."""

from pathlib import Path

from PySide6.QtCore import QSettings


def ajustes():
    """Abre las preferencias propias de bisagra en el almacén de Qt."""
    return QSettings("EnFlujo", "bisagra")


def lista(clave):
    """Normaliza una preferencia de lista, incluida la representación de un solo texto."""
    valor = ajustes().value(clave, [])
    return [valor] if isinstance(valor, str) else list(valor or [])


def recordar(clave, ruta, limite):
    """Antepone una ruta absoluta al historial sin duplicados y limita su longitud."""
    ruta = str(Path(ruta).resolve())
    anteriores = lista(clave)
    valores = [ruta] + [
        p for p in anteriores if str(Path(p).resolve()).casefold() != ruta.casefold()
    ]
    ajustes().setValue(clave, valores[:limite])


def recordar_proyecto(ruta):
    """Recuerda el proyecto y su carpeta en los historiales de la aplicación."""
    recordar("proyectos_recientes", ruta, 10)
    recordar("carpetas_proyectos", Path(ruta).resolve().parent, 50)


def recordar_carpeta(ruta):
    """Recuerda una carpeta de trabajo sin duplicar sus rutas equivalentes."""
    recordar("carpetas_trabajo", ruta, 50)
