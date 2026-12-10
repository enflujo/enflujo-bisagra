"""Vistas reducidas y cachés acotadas para mostrar imágenes, separadas de la estimación.

Toda lectura de originales comprueba su identidad. Las vistas guardadas
son regenerables; el llamador verifica la fuente antes de utilizarlas.
"""

import threading
import uuid
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np
import rawpy

from bisagra.entrada_salida import huella_datos
from bisagra_escritorio.herramientas_video import ejecutable

from . import exportacion


class CacheFotogramas:
    """Caché LRU acotada en bytes y protegida para el acceso desde varios hilos."""

    def __init__(self, max_bytes=128 * 1024 * 1024):
        self.max_bytes = max_bytes
        self.bytes = 0
        self.items = OrderedDict()
        self.lock = threading.Lock()

    def get(self, key):
        with self.lock:
            if key not in self.items:
                return None
            value, size = self.items.pop(key)
            self.items[key] = (value, size)
            return value

    def clear(self):
        with self.lock:
            self.items.clear()
            self.bytes = 0

    def put(self, key, value, size):
        with self.lock:
            if key in self.items:
                self.bytes -= self.items.pop(key)[1]
            if size > self.max_bytes:
                return value
            self.items[key] = (value, size)
            self.bytes += size
            while self.bytes > self.max_bytes:
                self.bytes -= self.items.popitem(last=False)[1][1]
        return value


CACHE = CacheFotogramas()
_disk_writes = {}


def ruta_par(trabajo, fila):
    """Construye la ruta de una comparación a partir de la identidad de la medida."""
    identidad = huella_datos(
        {
            "layout": 3,
            "source": fila["source"],
            "matrix": fila.get("matrix"),
            "status": fila.get("status"),
        }
    )[:20]
    return Path(trabajo) / ".preview_cache" / f"bisagra_{fila['ordinal']:08d}_{identidad}.jpg"


def guardar_par(trabajo, fila, pic, budget=512 * 1024 * 1024):
    """Guarda una comparación JPEG regenerable y limita periódicamente su espacio."""
    ruta = ruta_par(trabajo, fila)
    ruta.parent.mkdir(exist_ok=True)
    ok, codificados = cv2.imencode(".jpg", pic, [cv2.IMWRITE_JPEG_QUALITY, 85])
    if not ok:
        return
    temporal = ruta.with_suffix(".writing")
    temporal.write_bytes(codificados.tobytes())
    temporal.replace(ruta)
    carpeta = str(ruta.parent)
    _disk_writes[carpeta] = _disk_writes.get(carpeta, 0) + 1
    if _disk_writes[carpeta] % 256 == 1:
        archivos = sorted(
            ((p.stat().st_mtime_ns, p.stat().st_size, p) for p in ruta.parent.glob("bisagra_*.jpg"))
        )
        total = sum(size for _, size, _ in archivos)
        for _, size, anterior in archivos:
            if total <= budget:
                break
            anterior.unlink(missing_ok=True)
            total -= size


def par_guardado(trabajo, fila):
    # Esta caché es regenerable; su uso exige comprobar antes la identidad del original.
    """Lee una comparación existente o devuelve None; no verifica el original.

    El llamador debe comprobar su identidad antes de usar esta vista.
    """
    ruta = ruta_par(trabajo, fila)
    return cv2.imread(str(ruta)) if ruta.exists() else None


def analisis_reducido(raiz, entrada, ancho, reader):
    # Verificar el original incluso con un acierto de caché para detectar reemplazos.
    """Reutiliza una lectura reducida solo después de verificar el original."""
    ruta = exportacion.ruta_verificada(raiz, {"source": entrada})
    key = ("analysis", str(ruta.resolve()), entrada["size"], entrada["mtime_ns"], ancho)
    value = CACHE.get(key)
    if value is None:
        value = reader(raiz, entrada, ancho)
        CACHE.put(key, value, value[0].nbytes)
    return value


def color(raiz, fila, dimensiones, max_width=1200):
    """Produce una vista de color reducida con caché ligada a identidad y dimensiones."""
    ruta = exportacion.ruta_verificada(raiz, fila)
    entrada = fila["source"]
    key = (
        "color-v1",
        str(ruta.resolve()),
        entrada["size"],
        entrada["mtime_ns"],
        tuple(dimensiones),
        max_width,
    )
    guardado = CACHE.get(key)
    if guardado is not None:
        return guardado
    if ruta.suffix.lower() != ".dng":
        imagen = cv2.imread(str(ruta), cv2.IMREAD_UNCHANGED)
        if imagen is None:
            raise ValueError("No se puede decodificar el original para el visor.")
        if list(imagen.shape[:2]) != list(dimensiones):
            raise ValueError("Cambió la geometría del original.")
        if imagen.dtype not in (np.uint8, np.uint16):
            raise ValueError("Profundidad no admitida para el visor.")
        if imagen.ndim == 2:
            imagen = cv2.cvtColor(imagen, cv2.COLOR_GRAY2BGR)
        elif imagen.shape[2] == 4:
            if np.any(imagen[:, :, 3] != np.iinfo(imagen.dtype).max):
                raise ValueError("La transparencia requiere un lector de máscaras explícito.")
            imagen = imagen[:, :, :3]
        if imagen.shape[2] != 3:
            raise ValueError("Canales no admitidos para el visor.")
        escala = min(1, max_width / imagen.shape[1])
        pic = cv2.resize(
            imagen,
            (max(1, round(imagen.shape[1] * escala)), max(1, round(imagen.shape[0] * escala))),
            interpolation=cv2.INTER_AREA,
        )
        if pic.dtype == np.uint16:
            pic = np.uint8(np.round(pic.astype(np.float32) / 257))
        exportacion.ruta_verificada(raiz, fila)
        return CACHE.put(key, pic, pic.nbytes)
    with rawpy.imread(str(ruta)) as original:
        if list(original.raw_image_visible.shape) != list(dimensiones):
            raise ValueError("Cambió la geometría del original.")
        if (
            original.raw_pattern is None
            or original.raw_pattern.shape != (2, 2)
            or original.num_colors != 3
            or original.sizes.flip != 0
            or original.sizes.pixel_aspect != 1
        ):
            raise ValueError(
                "Previsualización: DNG Bayer sin giro pendiente y píxel cuadrado requerido."
            )
        rgb = original.postprocess(
            half_size=True,
            output_bps=16,
            gamma=(1, 1),
            no_auto_bright=True,
            use_camera_wb=True,
            use_auto_wb=False,
            output_color=rawpy.ColorSpace.sRGB,
            user_flip=0,
        )
    exportacion.ruta_verificada(raiz, fila)
    h, w = rgb.shape[:2]
    escala = min(1, max_width / w)
    rgb = cv2.resize(
        rgb, (max(1, round(w * escala)), max(1, round(h * escala))), interpolation=cv2.INTER_AREA
    )
    imagen = rgb.astype(np.float32) / 65535
    imagen = np.where(imagen < 0.018, imagen * 4.5, 1.099 * np.power(imagen, 0.45) - 0.099)
    pic = cv2.cvtColor(np.uint8(np.clip(imagen, 0, 1) * 255), cv2.COLOR_RGB2BGR)
    return CACHE.put(key, pic, pic.nbytes)


def vista_original(raiz, entrada, ancho, reader):
    """Prepara el original reducido con la geometría solicitada para el visor."""
    g, meta = analisis_reducido(raiz, entrada, ancho, reader)
    pic = color(raiz, {"source": entrada}, meta["original_shape"], g.shape[1])
    # La reducción Bayer puede redondear distinto en tamaños impares; conservar
    # anotaciones y matrices en la base de centros de análisis, incluida su altura redondeada.
    if pic.shape[:2] != g.shape:
        pic = cv2.resize(pic, (g.shape[1], g.shape[0]), interpolation=cv2.INTER_AREA)
    return pic, meta


def par_original(raiz, fila, dimensiones):
    """Crea una comparación desde el original y la medida guardada, sin estimar."""
    from .motor import par_comparativo

    meta = fila["metadata"]
    alto, ancho = meta["analysis_shape"]
    pic = color(raiz, fila, meta["original_shape"], ancho)
    if pic.shape[:2] != (alto, ancho):
        pic = cv2.resize(pic, (ancho, alto), interpolation=cv2.INTER_AREA)
    return par_comparativo(pic, fila, dimensiones)


def mapa_pixeles(source_shape, dest_shape):
    """Construye el mapa de centros de píxel entre dos tamaños (alto, ancho)."""
    sy = source_shape[0] / dest_shape[0]
    sx = source_shape[1] / dest_shape[1]
    return np.array([[sx, 0, (sx - 1) / 2], [0, sy, (sy - 1) / 2], [0, 0, 1.0]])


def representacion(pic, fila, dimensiones, ajustes, empty_color=(150, 45, 190)):
    """Dibuja la geometría de entrega a resolución de visor y calcula su parte sin cobertura."""
    ancho, alto, _ = exportacion.validar_ajustes(ajustes, dimensiones)
    escala = min(1, 1000 / ancho, 700 / alto)
    pw = max(1, round(ancho * escala))
    ph = max(1, round(alto * escala))
    m = (
        np.linalg.inv(mapa_pixeles((alto, ancho), (ph, pw)))
        @ exportacion.componer(exportacion.matriz_efectiva(fila, ajustes), dimensiones, ajustes)
        @ mapa_pixeles(dimensiones, pic.shape[:2])
    )
    imagen = cv2.warpAffine(pic, m[:2], (pw, ph), flags=cv2.INTER_LINEAR)
    mascara = cv2.warpAffine(
        np.ones(pic.shape[:2], np.uint8), m[:2], (pw, ph), flags=cv2.INTER_NEAREST
    )
    cw, ch = ajustes["crop"][2:]
    mascara[:, int(np.ceil(cw * pw / ancho)) :] = 0
    mascara[int(np.ceil(ch * ph / alto)) :, :] = 0
    imagen[mascara == 0] = empty_color
    return imagen, float(np.mean(mascara == 0))


def color_movimiento(trabajo, raiz, fila, dimensiones, ancho=800):
    """Reutiliza proxies de color regenerables entre previsualizaciones de encuadre."""
    exportacion.ruta_verificada(raiz, fila)
    carpeta = Path(trabajo) / ".motion_preview"
    carpeta.mkdir(exist_ok=True)
    identidad = huella_datos(
        {
            "layout": 2,
            "source": fila["source"],
            "shape": dimensiones,
            "width": ancho,
            "reader": "color-v1",
        }
    )[:24]
    ruta = carpeta / f"color_{identidad}.jpg"
    pic = cv2.imread(str(ruta)) if ruta.exists() else None
    if pic is not None:
        return pic
    pic = color(raiz, fila, dimensiones, ancho)
    exportacion.ruta_verificada(raiz, fila)
    ok, codificados = cv2.imencode(".jpg", pic, [cv2.IMWRITE_JPEG_QUALITY, 92])
    if ok:
        temporal = carpeta / f"{identidad}-{uuid.uuid4().hex}.writing"
        try:
            temporal.write_bytes(codificados.tobytes())
            temporal.replace(ruta)
        finally:
            temporal.unlink(missing_ok=True)
        key = str(carpeta)
        _disk_writes[key] = _disk_writes.get(key, 0) + 1
        if _disk_writes[key] % 64 == 1:
            limpiar_vistas_movimiento(carpeta)
    return pic


def limpiar_vistas_movimiento(carpeta):
    """Limita las copias de reproducción regenerables sin tocar medidas ni originales."""
    vistas = sorted(carpeta.glob("color_*.jpg"), key=lambda p: p.stat().st_mtime_ns)
    total = sum(p.stat().st_size for p in vistas)
    for anterior in vistas:
        if total <= 512 * 1024 * 1024:
            break
        try:
            size = anterior.stat().st_size
            anterior.unlink()
            total -= size
        except OSError:
            pass


def preparar_movimiento(trabajo, raiz, filas, dimensiones, ajustes, progreso, control):
    """Genera una copia de reproducción en color con la geometría final de encuadre.

    Reutiliza medidas y proxies; no estima ni produce un máster. Limita
    las lecturas simultáneas y conserva el orden de salida.
    """
    from .motor import Video

    fps = exportacion.validar_ajustes(ajustes, dimensiones)[2]
    ffmpeg = ejecutable("ffmpeg")
    if not ffmpeg:
        raise ValueError("FFmpeg no está disponible para preparar la vista en movimiento.")
    if not filas:
        raise ValueError("No hay fotogramas incluidos en el tramo elegido.")
    carpeta = Path(trabajo) / ".motion_preview"
    carpeta.mkdir(exist_ok=True)
    ruta = carpeta / f"clip_{uuid.uuid4().hex}.mp4"
    temporal = ruta.with_suffix(".writing.mp4")
    video = None
    try:

        def prepare(fila):
            exportacion.comprobar_cancelacion(control)
            pic = color_movimiento(trabajo, raiz, fila, dimensiones)
            exportacion.comprobar_cancelacion(control)
            return representacion(pic, fila, dimensiones, ajustes, empty_color=(0, 0, 0))[0]

        # Anticipar lecturas RAW con un límite conserva el orden de salida.
        with ThreadPoolExecutor(max_workers=min(4, len(filas))) as grupo_tareas:
            for i, fotograma in enumerate(grupo_tareas.map(prepare, filas, buffersize=4)):
                exportacion.comprobar_cancelacion(control)
                # H.264 4:2:0 exige dimensiones pares; el relleno solo afecta a la copia del visor.
                fotograma = cv2.copyMakeBorder(
                    fotograma,
                    0,
                    fotograma.shape[0] % 2,
                    0,
                    fotograma.shape[1] % 2,
                    cv2.BORDER_CONSTANT,
                    value=0,
                )
                if video is None:
                    video = Video(
                        temporal,
                        fotograma.shape[:2],
                        str(fps),
                        {"ffmpeg": ffmpeg, "encoder": "libx264"},
                        control,
                    )
                video.write(fotograma)
                progreso(
                    round((i + 1) / len(filas) * 100),
                    f"Preparando vista en movimiento: {i + 1}/{len(filas)}",
                )
        video.close()
        video = None
        exportacion.comprobar_cancelacion(control)
        temporal.replace(ruta)
        # Limitar proxies y vistas antiguas regenerables conservando los análisis.
        limpiar_vistas_movimiento(carpeta)
        fragmentos = sorted(carpeta.glob("clip_*.mp4"), key=lambda p: p.stat().st_mtime_ns)
        for anterior in fragmentos[:-3]:
            try:
                anterior.unlink()
            except OSError:
                pass
        return {"path": str(ruta.resolve()), "frames": len(filas), "fps": str(fps)}
    finally:
        if video:
            video.close(abort=True)
        temporal.unlink(missing_ok=True)
        temporal.with_suffix(".log").unlink(missing_ok=True)
