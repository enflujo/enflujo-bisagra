"""Nombres compactos y reservas persistentes de versión para los lotes de video."""

import json
import re
from datetime import datetime
from pathlib import Path


def fecha_exportacion():
    """Fecha de exportación en la zona horaria local del computador."""
    return datetime.now().astimezone().strftime("%Y%m%d")


def siguiente_version(raiz, carpeta, nombre):
    """Combina el historial del trabajo con las versiones existentes en el destino."""
    mayor = 0
    for archivo in (Path(raiz) / "exportaciones").glob("v*.json"):
        coincidencia = re.fullmatch(r"v([0-9]+)\.json", archivo.name)
        if coincidencia:
            mayor = max(mayor, int(coincidencia[1]))
    if carpeta is not None and Path(carpeta).exists():
        for archivo in Path(carpeta).iterdir():
            if archivo.name.startswith(nombre + "_"):
                coincidencia = re.search(r"_v([0-9]+)\.[^.]+(?:\.json|\.sha256)?$", archivo.name)
                if coincidencia:
                    mayor = max(mayor, int(coincidencia[1]))
    return mayor + 1


def nombre_archivo(nombre, fecha, preset, ancho, alto, version, extension, muestra=False):
    """Identificador, fecha, códec/perfil, dimensiones efectivas y versión del lote."""
    codec = "h264" if preset == "h264_nvenc" else preset
    base = nombre + ("_muestra" if muestra else "")
    return f"{base}_{fecha}_{codec}_{ancho}x{alto}_v{version:03d}{extension}"


def reservar(raiz, carpeta, nombre, fecha, planes):
    """Consume un número por lote mediante creación exclusiva, incluso si luego falla."""
    historial = Path(raiz) / "exportaciones"
    historial.mkdir(parents=True, exist_ok=True)
    while True:
        version = siguiente_version(raiz, carpeta, nombre)
        registro = historial / f"v{version:03d}.json"
        try:
            with registro.open("x", encoding="utf-8") as archivo:
                json.dump(
                    dict(
                        schema=1,
                        estado="numero_reservado",
                        version=version,
                        fecha=fecha,
                        nombre_base=nombre,
                        creado=datetime.now().astimezone().isoformat(),
                        salidas=[
                            dict(preset=p["preset"], width=p["width"], height=p["height"])
                            for p in planes
                        ],
                    ),
                    archivo,
                    ensure_ascii=False,
                    indent=2,
                )
            return version
        except FileExistsError:
            continue
