"""Locate user script folders and maintain the menu importer without launching Fusion."""
from pathlib import Path
import os
import sys
import time

NOMBRE = 'bisagra Importar.lua'


def contenido_importador(loader=''):
    import json
    return Path(__file__).with_name('lanzador_fusion.lua').read_text(encoding='utf-8').replace(
        '@@LOADER@@', json.dumps(str(loader), ensure_ascii=True))


def carpetas_scripts(producto='resolve', sistema=None, home=None, entorno=None):
    """Ordered user then shared paths; a suggested path is not proof of installation."""
    sistema = sistema or sys.platform
    home = Path(home) if home is not None else Path.home()
    entorno = os.environ if entorno is None else entorno
    producto_nombre = 'DaVinci Resolve' if producto == 'resolve' else 'Fusion'
    if sistema == 'win32':
        usuario = Path(entorno.get('APPDATA') or home/'AppData'/'Roaming')/'Blackmagic Design'/producto_nombre
        comun = Path(entorno.get('PROGRAMDATA') or 'C:/ProgramData')/'Blackmagic Design'/producto_nombre
        bases = [usuario/'Support'/'Fusion', usuario/'Fusion', comun/'Fusion'] if producto == 'resolve' else [usuario, comun]
    elif sistema == 'darwin':
        usuario = home/'Library'/'Application Support'/'Blackmagic Design'/producto_nombre
        comun = Path('/Library/Application Support/Blackmagic Design')/producto_nombre
        bases = [usuario/'Fusion', comun/'Fusion'] if producto == 'resolve' else [usuario, comun]
    elif sistema.startswith('linux'):
        usuario = home/'.local'/'share'/'DaVinciResolve'/'Fusion'
        bases = [usuario, Path('/opt/resolve/Fusion'), home/'resolve'/'Fusion'] if producto == 'resolve' else [home/'.fusion'/'BlackmagicDesign'/'Fusion']
    else:
        return []
    return [base/'Scripts'/'Comp' for base in bases]


def detectar_carpeta(candidatas):
    for ruta in candidatas:
        if (ruta/NOMBRE).is_file():
            return ruta
    for ruta in candidatas:
        if ruta.is_dir():
            return ruta
    for ruta in candidatas:
        if ruta.parent.parent.is_dir():
            return ruta
    return candidatas[0] if candidatas else None


def estado_importador(folder):
    ruta = Path(folder)/NOMBRE
    if not ruta.exists():
        return 'ausente'
    contenido = ruta.read_text(encoding='utf-8-sig')
    if contenido.replace('\r\n', '\n') == contenido_importador().replace('\r\n', '\n'):
        return 'actual'
    if contenido.startswith('-- bisagra:'):
        return 'anterior'
    return 'distinto'


def instalar_importador(folder):
    """Explicit install/update action; preserve every previous non-current file."""
    folder = Path(folder).expanduser()
    if folder.name.lower() != 'comp' or folder.parent.name.lower() != 'scripts':
        raise ValueError('Selecciona la carpeta Comp dentro de Scripts. Puedes crearla desde el selector de carpetas.')
    folder.mkdir(parents=True, exist_ok=True)
    ruta = folder/NOMBRE
    estado = estado_importador(folder)
    copia = None
    if estado == 'actual':
        return ruta, copia
    if ruta.exists():
        copia = folder/(NOMBRE+'.'+str(time.time_ns())+'.bak')
        with copia.open('xb') as archivo:
            archivo.write(ruta.read_bytes())
    import tempfile
    temporal = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=folder, delete=False) as archivo:
            temporal = Path(archivo.name)
            archivo.write(contenido_importador())
        os.replace(temporal, ruta)
    finally:
        if temporal is not None:
            temporal.unlink(missing_ok=True)
    return ruta, copia
