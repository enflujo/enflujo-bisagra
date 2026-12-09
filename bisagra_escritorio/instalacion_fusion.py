"""Detección de carpetas de scripts e instalación del lanzador sin abrir Fusion."""

import os
import sys
import time
from pathlib import Path

NOMBRE = "bisagra Importar.lua"


def contenido_importador(loader=""):
    """Lee el lanzador Lua empaquetado e inserta la ruta opcional del cargador."""
    import json

    return (
        Path(__file__)
        .with_name("lanzador_fusion.lua")
        .read_text(encoding="utf-8")
        .replace("@@LOADER@@", json.dumps(str(loader), ensure_ascii=True))
    )


def carpetas_scripts(producto="resolve", sistema=None, home=None, entorno=None):
    """Propone rutas de scripts de usuario y compartidas en ese orden.

    Una ruta sugerida no prueba que Resolve o Fusion estén instalados.
    Los argumentos permiten inspeccionar otro sistema sin abrir la aplicación.
    """
    sistema = sistema or sys.platform
    home = Path(home) if home is not None else Path.home()
    entorno = os.environ if entorno is None else entorno
    producto_nombre = "DaVinci Resolve" if producto == "resolve" else "Fusion"
    if sistema == "win32":
        usuario = (
            Path(entorno.get("APPDATA") or home / "AppData" / "Roaming")
            / "Blackmagic Design"
            / producto_nombre
        )
        comun = (
            Path(entorno.get("PROGRAMDATA") or "C:/ProgramData")
            / "Blackmagic Design"
            / producto_nombre
        )
        bases = (
            [usuario / "Support" / "Fusion", usuario / "Fusion", comun / "Fusion"]
            if producto == "resolve"
            else [usuario, comun]
        )
    elif sistema == "darwin":
        usuario = home / "Library" / "Application Support" / "Blackmagic Design" / producto_nombre
        comun = Path("/Library/Application Support/Blackmagic Design") / producto_nombre
        bases = (
            [usuario / "Fusion", comun / "Fusion"] if producto == "resolve" else [usuario, comun]
        )
    elif sistema.startswith("linux"):
        usuario = home / ".local" / "share" / "DaVinciResolve" / "Fusion"
        bases = (
            [usuario, Path("/opt/resolve/Fusion"), home / "resolve" / "Fusion"]
            if producto == "resolve"
            else [home / ".fusion" / "BlackmagicDesign" / "Fusion"]
        )
    else:
        return []
    return [base / "Scripts" / "Comp" for base in bases]


def detectar_carpeta(candidatas):
    """Prefiere un importador existente, una carpeta válida o la primera sugerencia."""
    for ruta in candidatas:
        if (ruta / NOMBRE).is_file():
            return ruta
    for ruta in candidatas:
        if ruta.is_dir():
            return ruta
    for ruta in candidatas:
        if ruta.parent.parent.is_dir():
            return ruta
    return candidatas[0] if candidatas else None


def estado_importador(carpeta):
    """Distingue un lanzador ausente, actual, anterior o ajeno sin escribirlo."""
    ruta = Path(carpeta) / NOMBRE
    if not ruta.exists():
        return "ausente"
    contenido = ruta.read_text(encoding="utf-8-sig")
    if contenido.replace("\r\n", "\n") == contenido_importador().replace("\r\n", "\n"):
        return "actual"
    if contenido.startswith("-- bisagra:"):
        return "anterior"
    return "distinto"


def instalar_importador(carpeta):
    """Instala el lanzador en Scripts/Comp preservando cualquier versión anterior.

    La copia de seguridad usa creación exclusiva y la actualización pasa
    por un temporal. Devuelve la ruta instalada y la copia, si fue necesaria.
    """
    carpeta = Path(carpeta).expanduser()
    if carpeta.name.lower() != "comp" or carpeta.parent.name.lower() != "scripts":
        raise ValueError(
            "Selecciona la carpeta Comp dentro de Scripts. Puedes crearla desde el selector de carpetas."
        )
    carpeta.mkdir(parents=True, exist_ok=True)
    ruta = carpeta / NOMBRE
    estado = estado_importador(carpeta)
    copia = None
    if estado == "actual":
        return ruta, copia
    if ruta.exists():
        copia = carpeta / (NOMBRE + "." + str(time.time_ns()) + ".bak")
        with copia.open("xb") as archivo:
            archivo.write(ruta.read_bytes())
    import tempfile

    temporal = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=carpeta, delete=False
        ) as archivo:
            temporal = Path(archivo.name)
            archivo.write(contenido_importador())
        os.replace(temporal, ruta)
    finally:
        if temporal is not None:
            temporal.unlink(missing_ok=True)
    return ruta, copia
