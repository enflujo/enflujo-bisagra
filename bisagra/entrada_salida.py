"""Lectura de originales, inventarios reproducibles y escrituras atómicas.

Las imágenes de análisis usan intensidades float32 entre 0 y 1. El mapa
analysis_to_original transforma centros de píxel, incluida la reducción RAW.
En DNG, ambos espacios usan la orientación normalizada del original.
Las claves de metadatos y de inventario forman parte del contrato persistido.
"""

import hashlib
import json
import os
import re
from pathlib import Path

import cv2
import numpy as np
import rawpy
import tifffile

SUPPORTED = {".dng", ".png", ".tif", ".tiff", ".jpg", ".jpeg"}


def huella_datos(datos):
    """Calcula SHA-256 de datos serializables con claves JSON ordenadas.

    La representación compacta permite comparar estructuras sin depender del
    orden de inserción de sus claves. No valida los valores del documento.
    """
    return hashlib.sha256(
        json.dumps(datos, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def huella_archivo(ruta):
    """Calcula SHA-256 leyendo el archivo en binario, sin modificarlo."""
    with Path(ruta).open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def guardar_json_atomico(ruta, datos):
    """Guarda datos JSON mediante un archivo temporal y reemplazo atómico.

    Crea el directorio padre y sincroniza el temporal antes del reemplazo.
    Rechaza NaN e infinitos; los errores de serialización o de disco se
    propagan al llamador. Solo admite un escritor por ruta a la vez.
    """
    ruta = Path(ruta)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    temporal = ruta.with_suffix(ruta.suffix + ".tmp")
    with temporal.open("w", encoding="utf-8") as f:
        json.dump(datos, f, ensure_ascii=False, indent=2, allow_nan=False)
        f.flush()
        os.fsync(f.fileno())
    os.replace(temporal, ruta)


def clave_natural(p):
    """Ordena un nombre por tramos numéricos: 2.png queda antes de 10.png."""
    return tuple((0, int(s)) if s.isdigit() else (1, s.lower()) for s in re.split(r"(\d+)", p.name))


def inventario(raiz):
    """Enumera imágenes compatibles del directorio, en orden natural.

    Devuelve entradas con name, size y mtime_ns, sin recorrer subcarpetas.
    Lanza ValueError si no encuentra imágenes; tamaño y fecha permiten
    comprobar después si un original cambió.
    """
    raiz = Path(raiz).resolve()
    archivos = sorted(
        [p for p in raiz.iterdir() if p.is_file() and p.suffix.lower() in SUPPORTED],
        key=clave_natural,
    )
    if not archivos:
        raise ValueError(f"No hay una secuencia de imágenes compatible en {raiz}")
    return [
        {"name": p.name, "size": p.stat().st_size, "mtime_ns": p.stat().st_mtime_ns}
        for p in archivos
    ]


def inventario_fuente(especificacion):
    """Valida y devuelve el inventario congelado de una especificación.

    Si no contiene source_files, reconstruye el inventario del directorio.
    Cuando hay inventario guardado, las capturas nuevas no desplazan sus
    índices. Rechaza originales ausentes, modificados o una huella distinta.
    """
    archivos = especificacion.get("source_files")
    if archivos is None:
        archivos = inventario(especificacion["source_root"])
    else:
        for entrada in archivos:
            ruta = Path(especificacion["source_root"]) / entrada["name"]
            try:
                atributos = ruta.stat()
            except FileNotFoundError:
                raise ValueError("Falta un original del análisis: " + entrada["name"]) from None
            if atributos.st_size != entrada["size"] or atributos.st_mtime_ns != entrada["mtime_ns"]:
                raise ValueError(
                    "El original cambió (tamaño o fecha): "
                    + entrada["name"]
                    + ". Si aún se está escribiendo, espera a que termine y vuelve a detectar las referencias."
                )
    if (
        especificacion.get("source_inventory_digest")
        and huella_datos(archivos) != especificacion["source_inventory_digest"]
    ):
        raise ValueError("Cambió el inventario de originales del análisis.")
    return archivos


def destino_seguro(ruta, fuente):
    """Resuelve el destino y rechaza rutas dentro de la carpeta de originales.

    Devuelve un Path absoluto. No crea directorios ni comprueba si la
    salida ya existe; esa política corresponde a cada operación.
    """
    ruta = Path(ruta).resolve()
    fuente = Path(fuente).resolve()
    if ruta == fuente or ruta.is_relative_to(fuente):
        raise ValueError("El destino debe estar fuera de la carpeta de originales")
    return ruta


def validar_dng(original):
    """Admite Bayer RGB cuadrado, sin orientación o con reflejo horizontal."""
    if (
        original.raw_pattern is None
        or original.raw_pattern.shape != (2, 2)
        or original.num_colors != 3
    ):
        raise ValueError("DNG no compatible: se requiere un mosaico Bayer RGB 2×2.")
    if original.sizes.pixel_aspect != 1:
        raise ValueError("DNG no compatible: se requieren píxeles cuadrados.")
    if original.sizes.flip not in (0, 1):
        raise ValueError(
            f"Orientación DNG no admitida (LibRaw flip={original.sizes.flip}); "
            "se admite sin orientación o con reflejo horizontal (h-flip)."
        )


def orientar_dng(imagen, orientacion):
    """Normaliza el h-flip en la misma base para análisis, visor y entrega.

    El revelado usa user_flip=0; la orientación se aplica una sola vez aquí.
    Las coordenadas originales del análisis se refieren a la imagen orientada.
    """
    if orientacion == 1:
        return np.ascontiguousarray(imagen[:, ::-1])
    if orientacion != 0:
        raise ValueError(f"Orientación DNG no admitida (LibRaw flip={orientacion}).")
    return imagen


def validar_orientacion_analisis(metadatos):
    """Impide reutilizar matrices antiguas en una base de orientación distinta."""
    if metadatos.get("orientation", 0) != 0 and not metadatos.get("orientation_applied"):
        raise ValueError(
            "Este análisis DNG se hizo sin aplicar la orientación. "
            "Vuelve a detectar las referencias y crea otro análisis."
        )


def leer_analisis(ruta, ancho_maximo=1200, preparacion=None):
    """Lee luminancia float32 y su mapa de centros de píxel al original.

    Reduce el ancho como máximo a ancho_maximo, conservando la proporción
    con redondeo de altura. Para Bayer promedia los dos verdes de cada
    celda 2×2; para otras imágenes usa la luminancia de OpenCV. Devuelve
    (imagen, metadatos) y aplica la preparación de intensidad solicitada.

    Rechaza mosaicos, canales, transparencia y tipos de datos sin un
    lector explícito. La lectura no altera el archivo fuente.
    """
    ruta = Path(ruta)
    if ruta.suffix.lower() == ".dng":
        with rawpy.imread(str(ruta)) as original:
            validar_dng(original)
            a = original.raw_image_visible.astype(np.float32)
            patron = original.raw_pattern
            if patron is None or patron.shape != (2, 2) or any(s % 2 for s in a.shape):
                raise ValueError("Mosaico RAW no admitido; hace falta un lector específico")
            verdes = [
                (y, x)
                for y in range(2)
                for x in range(2)
                if original.color_desc[patron[y, x]] == ord("G")
            ]
            if len(verdes) != 2:
                raise ValueError("Se esperaban dos posiciones verdes en el mosaico de color")
            planos = [
                (a[y::2, x::2] - original.black_level_per_channel[patron[y, x]])
                / (original.white_level - original.black_level_per_channel[patron[y, x]])
                for y, x in verdes
            ]
            g = orientar_dng(
                np.mean(planos, axis=0).astype(np.float32), original.sizes.flip
            )
            # En Bayer, el promedio de los verdes diagonales se sitúa en el centro de la celda 2×2.
            H, W = a.shape
            metadatos = {
                "reader": "rawpy-green-CFA",
                "original_shape": [H, W],
                "stored_bits": None,
                "raw_white": int(original.white_level),
                "raw_black": list(original.black_level_per_channel),
                "orientation": int(original.sizes.flip),
                "orientation_applied": True,
                "color": "sensor green, not rendered RGB",
            }
        with tifffile.TiffFile(ruta) as t:
            metadatos["stored_bits"] = int(t.pages[0].bitspersample)
    else:
        a = cv2.imread(str(ruta), cv2.IMREAD_UNCHANGED)
        if a is None:
            raise ValueError(f"No se puede decodificar {ruta}")
        if a.ndim not in (2, 3) or (a.ndim == 3 and a.shape[2] not in (3, 4)):
            raise ValueError("Canales de imagen no admitidos")
        if a.ndim == 3 and a.shape[2] == 4 and np.any(a[:, :, 3] != np.iinfo(a.dtype).max):
            raise ValueError("La transparencia requiere un lector de máscaras explícito")
        H, W = a.shape[:2]
        metadatos = {
            "reader": "opencv",
            "original_shape": [H, W],
            "stored_bits": a.dtype.itemsize * 8,
            "dtype": str(a.dtype),
            "color": "encoded image luminance; profile not interpreted",
        }
        if a.dtype.kind not in "ui":
            raise ValueError(
                "Las imágenes en coma flotante requieren normalización explícita de luminancia y exposición"
            )
        g = a.astype(np.float32) / np.iinfo(a.dtype).max
        if g.ndim == 3:
            g = cv2.cvtColor(g[:, :, :3], cv2.COLOR_BGR2GRAY)
    aw = min(ancho_maximo, g.shape[1])
    ah = round(g.shape[0] * aw / g.shape[1])
    g = cv2.resize(g, (aw, ah), interpolation=cv2.INTER_AREA).astype(np.float32)
    sx = W / aw
    sy = H / ah
    metadatos["analysis_shape"] = [ah, aw]
    metadatos["analysis_to_original"] = [[sx, 0, (sx - 1) / 2], [0, sy, (sy - 1) / 2], [0, 0, 1]]
    from .preparacion import preparar_imagen

    return preparar_imagen(np.clip(g, 0, 1), preparacion), metadatos


def leer_color_16(ruta):
    """Devuelve imagen de entrega en orden BGR y descripción de su codificación.

    Los DNG se revelan a 16 bits con balance de cámara y gamma lineal.
    Las imágenes de 8 bits se expanden al contenedor de 16 bits, sin
    aumentar su precisión. Esta salida no preserva los datos RAW.
    """
    ruta = Path(ruta)
    if ruta.suffix.lower() == ".dng":
        with rawpy.imread(str(ruta)) as original:
            validar_dng(original)
            orientacion = original.sizes.flip
            rgb = original.postprocess(
                output_bps=16,
                gamma=(1, 1),
                no_auto_bright=True,
                use_camera_wb=True,
                output_color=rawpy.ColorSpace.sRGB,
                user_flip=0,
            )
            rgb = orientar_dng(rgb, orientacion)
        return cv2.cvtColor(
            rgb, cv2.COLOR_RGB2BGR
        ), "linear sRGB primaries; camera WB; LibRaw; no embedded ICC; not RAW preservation"
    a = cv2.imread(str(ruta), cv2.IMREAD_UNCHANGED)
    if a is None or a.dtype not in (np.uint8, np.uint16):
        raise ValueError("Entrada no admitida para la generación final")
    if a.dtype == np.uint8:
        a = a.astype(np.uint16) * 257
    return a, "input encoded values; 8-bit sources gain no precision from 16-bit container"
