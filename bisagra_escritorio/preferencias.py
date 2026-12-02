"""Historial local de proyectos y carpetas de trabajo."""
from pathlib import Path
from PySide6.QtCore import QSettings


def ajustes():
    return QSettings('EnFlujo', 'bisagra')


def lista(clave):
    valor=ajustes().value(clave, [])
    return [valor] if isinstance(valor,str) else list(valor or [])


def recordar(clave,ruta,limite):
    ruta=str(Path(ruta).resolve());anteriores=lista(clave)
    valores=[ruta]+[p for p in anteriores if str(Path(p).resolve()).casefold()!=ruta.casefold()]
    ajustes().setValue(clave,valores[:limite])


def recordar_proyecto(ruta):
    recordar('proyectos_recientes',ruta,10)
    recordar('carpetas_proyectos',Path(ruta).resolve().parent,50)


def recordar_carpeta(ruta):
    recordar('carpetas_trabajo',ruta,50)
