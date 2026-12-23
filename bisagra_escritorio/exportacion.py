"""Exportación de vídeo desde originales y medidas previamente calculadas.

Comprueba fuentes, decisiones, encuadre y codificador antes de exportar.
La salida temporal se verifica antes de ocupar el destino definitivo;
la cancelación elimina la salida incompleta.
"""

import hashlib
import json
import os
import subprocess
import tempfile
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction
from pathlib import Path

import cv2
import numpy as np
import rawpy

from bisagra.concurrencia import mapear_acotado
from bisagra.entrada_salida import (
    destino_seguro,
    guardar_json_atomico,
    huella_datos,
    orientar_dng,
    validar_dng,
    validar_orientacion_analisis,
)
from bisagra.proceso import registros
from bisagra_escritorio import nombres_exportacion
from bisagra_escritorio.herramientas_video import detener_proceso, ejecutable

OCULTO = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def eliminar_temporal(ruta):
    """Espera la liberación de archivos al terminar un proceso en Windows."""
    limite = time.monotonic() + 3
    while True:
        try:
            ruta.unlink(missing_ok=True)
            return
        except PermissionError:
            if os.name != "nt" or time.monotonic() >= limite:
                raise
            time.sleep(0.05)


CONFIGURACIONES_SALIDA = {
    "prores4444": (
        "Apple ProRes 4444 · candidato a copia matriz, entrada 10 bits",
        "prores_ks",
        "yuv444p10le",
        "4",
        ".mov",
    ),
    "prores422hq": (
        "Apple ProRes 422 HQ · 10 bits, 4:2:2",
        "prores_ks",
        "yuv422p10le",
        "3",
        ".mov",
    ),
    "h264": ("H.264 · 8 bits, 4:2:0 · CPU", "libx264", "yuv420p", None, ".mp4"),
    "h264_nvenc": ("H.264 · 8 bits, 4:2:0 · NVIDIA NVENC", "h264_nvenc", "yuv420p", None, ".mp4"),
}
COLOR = (
    "DNG Bayer → LibRaw AHD, WB de cámara, sin brillo automático, RGB lineal "
    "con primarias sRGB/BT.709, recorte a [0,1] → geometría lineal → OETF BT.709 "
    "→ YCbCr BT.709 limitado. Sin conservación RAW, audio, ICC ni calibración de cámara certificada."
)
CALIDADES = {"alta": 18, "equilibrada": 23, "compacta": 28}


def codificacion(ajustes, preset=None):
    """Valida la calidad y velocidad del codificador, con valores independientes."""
    preset = preset or ajustes["preset"]
    configuraciones = ajustes.get("codificacion", {})
    if not isinstance(configuraciones, dict) or set(configuraciones) - {"h264", "h264_nvenc"}:
        raise ValueError("Configuración de codificación inválida.")
    valores = configuraciones.get(preset, {})
    if not isinstance(valores, dict):
        raise ValueError("Configuración de codificación inválida.")
    if preset not in ("h264", "h264_nvenc"):
        return {}
    gpu = preset == "h264_nvenc"
    parametro = "cq" if gpu else "crf"
    calidad = valores.get(parametro, 18)
    velocidad = valores.get("velocidad", "p4" if gpu else "medium")
    velocidades = {"p1", "p2", "p3", "p4", "p5", "p6", "p7"} if gpu else {"fast", "medium", "slow"}
    if set(valores) - {parametro, "velocidad"}:
        raise ValueError(f"Parámetros no admitidos para {preset}.")
    if (
        type(calidad) is not int
        or not (1 if gpu else 0) <= calidad <= 51
        or not isinstance(velocidad, str)
        or velocidad not in velocidades
    ):
        raise ValueError(
            f"Revisa {parametro.upper()} ({1 if gpu else 0}–51) y velocidad de {preset}."
        )
    return {parametro: calidad, "velocidad": velocidad}


def salidas_elegidas(ajustes):
    """Obtiene los formatos del lote; los ajustes anteriores siguen siendo una salida."""
    salidas = ajustes.get("salidas", [ajustes.get("preset")])
    if (
        not isinstance(salidas, list)
        or not salidas
        or len(salidas) > len(CONFIGURACIONES_SALIDA)
        or any(not isinstance(s, str) or s not in CONFIGURACIONES_SALIDA for s in salidas)
        or len(set(salidas)) != len(salidas)
    ):
        raise ValueError("Selecciona al menos un formato, sin repetir.")
    for salida in salidas:
        codificacion(ajustes, salida)
    return list(salidas)


def filas_seleccionadas(filas, ajustes):
    """Aplica exclusiones y después el intervalo de muestra, en índices de salida."""
    from .revision import filas_entrega

    incluidas = filas_entrega(filas)
    muestra = ajustes.get("muestra")
    if muestra is not None:
        if not isinstance(muestra, dict) or set(muestra) != {"inicio", "fotogramas"}:
            raise ValueError("Intervalo de muestra inválido.")
        inicio, cantidad = muestra["inicio"], muestra["fotogramas"]
        if (
            type(inicio) is not int
            or type(cantidad) is not int
            or inicio < 0
            or cantidad < 1
            or inicio >= len(incluidas)
        ):
            raise ValueError(
                "La muestra debe comenzar en un fotograma incluido y contener cuadros."
            )
        incluidas = incluidas[inicio : inicio + cantidad]
    if not incluidas:
        raise ValueError("No hay fotogramas incluidos en la entrega.")
    return incluidas


def plan_exportacion(
    trabajo, ajustes, carpeta=None, nombre="estabilizado", *, fecha=None, version=None
):
    """Describe los archivos y parámetros efectivos sin leer ni revelar originales."""
    if (
        not isinstance(nombre, str)
        or not nombre.strip()
        or len(nombre) > 100
        or nombre != nombre.strip()
        or any(c in nombre for c in '<>:"/\\|?*')
        or nombre.endswith(".")
        or any(ord(c) < 32 for c in nombre)
    ):
        raise ValueError("Usa un nombre de salida sin rutas ni caracteres especiales.")
    analisis, especificacion, filas = cargar_analisis(trabajo)
    ancho, alto, fps = validar_ajustes(
        ajustes, especificacion["calibration"]["reference_meta"]["original_shape"]
    )
    incluidas = filas_seleccionadas(filas, ajustes)
    fecha = fecha or nombres_exportacion.fecha_exportacion()
    version = version or nombres_exportacion.siguiente_version(
        ruta_ajustes(analisis).parent, carpeta, nombre
    )
    elegidas = salidas_elegidas(ajustes)
    if "h264" in elegidas and "h264_nvenc" in elegidas:
        raise ValueError("Elige un solo codificador H.264 por lote.")
    planes = []
    for preset in elegidas:
        extension = CONFIGURACIONES_SALIDA[preset][4]
        archivo = nombres_exportacion.nombre_archivo(
            nombre,
            fecha,
            preset,
            ancho,
            alto,
            version,
            extension,
            muestra=ajustes.get("muestra") is not None,
        )
        salida = dict(ajustes, preset=preset)
        planes.append(
            dict(
                preset=preset,
                fecha=fecha,
                version=version,
                nombre=archivo,
                destino=str(Path(carpeta) / archivo) if carpeta is not None else None,
                width=ancho,
                height=alto,
                fps=str(fps),
                frames=len(incluidas),
                duration=str(Fraction(len(incluidas), 1) / fps),
                pix_fmt=CONFIGURACIONES_SALIDA[preset][2],
                codificacion=codificacion(salida),
                argumentos=argumentos_salida(salida),
            )
        )
    return planes


def comprobar_cancelacion(control):
    """Interrumpe una exportación que recibió una solicitud de cancelación."""
    if control.is_set():
        raise InterruptedError("Exportación cancelada. No se publicó un vídeo incompleto.")


def cargar_analisis(trabajo, aplicar_revision=True):
    """Carga un análisis completo y aplica las decisiones de revisión si se solicita.

    Devuelve ruta, especificación y filas. Rechaza avance incompleto o
    recuentos incompatibles; no recalcula ni escribe medidas.
    """
    trabajo = Path(trabajo)
    analisis = trabajo if (trabajo / "run.json").exists() else trabajo / "analysis"
    especificacion = json.loads((analisis / "run.json").read_text(encoding="utf-8"))
    progreso = json.loads((analisis / "progress.json").read_text(encoding="utf-8"))
    filas = list(registros(analisis))
    if not progreso.get("complete") or len(filas) != progreso["selected"] or not filas:
        raise ValueError("Se requiere un análisis terminado y completo.")
    if aplicar_revision:
        from .revision import aplicar_decisiones

        filas = aplicar_decisiones(analisis, especificacion, filas)
    return analisis, especificacion, filas


def ajustes_iniciales(trabajo):
    """Propone encuadre completo, cadencia y códec ligados a la firma del análisis."""
    analisis, especificacion, filas = cargar_analisis(trabajo)
    h, w = especificacion["calibration"]["reference_meta"]["original_shape"]
    return dict(
        schema=1,
        run_hash=especificacion["run_hash"],
        rotation=0.0,
        flip_horizontal=False,
        flip_vertical=False,
        crop=[0, 0, w, h],
        pad_right=0,
        pad_bottom=0,
        fps=str(especificacion.get("execution", {}).get("preview_fps", 18)),
        preset="prores4444",
        rejected="stop",
    )


def validar_ajustes(ajustes, dimensiones):
    """Valida encuadre, cadencia, códec y tratamiento explícito de pendientes.

    Devuelve ancho, alto y FPS como Fraction. No redondea dimensiones ni
    cambia el recorte para satisfacer un códec; esa compatibilidad se
    comprueba con el codificador instalado.
    """
    h, w = dimensiones
    if ajustes["preset"] not in CONFIGURACIONES_SALIDA:
        raise ValueError("Selecciona un códec disponible en bisagra.")
    codificacion(ajustes)
    try:
        fps = Fraction(str(ajustes["fps"]))
    except (ValueError, ZeroDivisionError):
        raise ValueError("FPS inválidos. Usa por ejemplo 18, 24 o 24000/1001.")
    if not 0 < fps <= 240:
        raise ValueError("La cadencia debe ser mayor que 0 y como máximo 240 fps.")
    if not np.isfinite(ajustes["rotation"]) or abs(ajustes["rotation"]) > 180:
        raise ValueError("La rotación debe estar entre −180 y 180 grados.")
    if any(
        type(ajustes.get(clave, False)) is not bool
        for clave in ("flip_horizontal", "flip_vertical")
    ):
        raise ValueError("Las opciones de inversión deben estar activadas o desactivadas.")
    x, y, cw, ch = ajustes["crop"]
    pr, pb = ajustes["pad_right"], ajustes["pad_bottom"]
    if (
        any(type(v) is not int for v in [x, y, cw, ch, pr, pb])
        or min(x, y, pr, pb) < 0
        or min(cw, ch) < 1
        or x + cw > w
        or y + ch > h
    ):
        raise ValueError(
            "El recorte debe estar dentro del lienzo de referencia y tener dimensiones positivas."
        )
    if max(cw + pr, ch + pb) > 32768:
        raise ValueError(
            "Dimensiones superiores al límite de seguridad 32768. Reduce recorte o bordes."
        )
    if ajustes["rejected"] not in ("stop", "uncorrected"):
        raise ValueError("Elige cómo tratar las estimaciones rechazadas.")
    return cw + pr, ch + pb, fps


def componer(matriz, dimensiones, ajustes):
    """Compone estabilización, giro, reflejos y recorte sobre centros de píxel.

    La matriz devuelta transforma fuente→salida. El giro positivo es
    antihorario; los reflejos usan los ejes del lienzo de referencia.
    """
    h, w = dimensiones
    giro = np.eye(3)
    giro[:2] = cv2.getRotationMatrix2D(((w - 1) / 2, (h - 1) / 2), ajustes["rotation"], 1)
    reflejo = np.eye(3)
    if ajustes.get("flip_horizontal", False):
        reflejo[0, 0] = -1
        reflejo[0, 2] = w - 1
    if ajustes.get("flip_vertical", False):
        reflejo[1, 1] = -1
        reflejo[1, 2] = h - 1
    recorte = np.eye(3)
    recorte[:2, 2] = -np.array(ajustes["crop"][:2])
    return recorte @ reflejo @ giro @ np.asarray(matriz, dtype=np.float64)


def matriz_efectiva(fila, ajustes):
    """Obtiene la matriz de entrega o exige una política explícita para un pendiente.

    Conservar sin estabilizar devuelve identidad sin aprobar la estimación.
    Las matrices aceptadas deben ser finitas e invertibles.
    """
    if fila.get("review_decision", {}).get("action") in ("keep", "exclude"):
        return np.eye(3)
    if fila["status"] == "accepted" and fila.get("matrix_source_to_reference_original") is not None:
        m = np.asarray(fila["matrix_source_to_reference_original"], dtype=np.float64)
        if (
            m.shape != (3, 3)
            or not np.isfinite(m).all()
            or not np.allclose(m[2], [0, 0, 1])
            or abs(np.linalg.det(m[:2, :2])) < 1e-10
        ):
            raise ValueError("Matriz inválida: " + fila["source"]["name"])
        return m
    if ajustes["rejected"] == "uncorrected":
        return np.eye(
            3
        )  # Política explícita de entrega; no se guarda como una estimación aceptada.
    raise ValueError(
        "Sin corrección válida: "
        + fila["source"]["name"]
        + ". Revisa el análisis o elige explícitamente «Conservar sin estabilizar»."
    )


def ruta_verificada(raiz, fila):
    """Comprueba que el original permanezca en su carpeta y conserve tamaño y fecha."""
    validar_orientacion_analisis(fila.get("metadata", {}))
    nombre = fila["source"]["name"]
    ruta = (Path(raiz) / nombre).resolve()
    if ruta.parent != Path(raiz).resolve():
        raise ValueError("Nombre de original fuera de la carpeta de captura.")
    s = ruta.stat()
    if s.st_size != fila["source"]["size"] or s.st_mtime_ns != fila["source"]["mtime_ns"]:
        raise ValueError("El original cambió desde el análisis: " + nombre)
    return ruta


def inspeccionar_dng(ruta):
    """Inspecciona la geometría Bayer y los metadatos necesarios para revelar el original."""
    if ruta.suffix.lower() != ".dng":
        raise ValueError(
            "Esta salida de color requiere DNG Bayer. No se asigna BT.709 a imágenes de perfil desconocido."
        )
    with rawpy.imread(str(ruta)) as raw:
        validar_original(raw)
        return dict(
            shape=list(raw.raw_image_visible.shape),
            white=int(raw.white_level),
            black=list(raw.black_level_per_channel),
            pattern=raw.raw_pattern.tolist(),
            wb=list(raw.camera_whitebalance),
            sensor_bits_ceiling=int(raw.white_level).bit_length(),
            orientation=int(raw.sizes.flip),
            orientation_applied=True,
        )


def validar_original(raw):
    """Contrasta la geometría y el sensor de un DNG con la fuente de la exportación."""
    validar_dng(raw)


def leer_lineal(ruta, dimensiones):
    """Revela un DNG a color lineal para la entrega, con comprobación de identidad."""
    if ruta.suffix.lower() != ".dng":
        raise ValueError(
            "Esta salida de color requiere DNG Bayer. No se asigna BT.709 a imágenes de perfil desconocido."
        )
    with rawpy.imread(str(ruta)) as raw:
        validar_original(raw)
        if list(raw.raw_image_visible.shape) != list(dimensiones):
            raise ValueError(
                "El DNG cambió de dimensiones; requiere otra calibración: " + ruta.name
            )
        orientacion = raw.sizes.flip
        rgb = raw.postprocess(
            output_bps=16,
            gamma=(1, 1),
            no_auto_bright=True,
            use_camera_wb=True,
            use_auto_wb=False,
            output_color=rawpy.ColorSpace.sRGB,
            user_flip=0,
            demosaic_algorithm=rawpy.DemosaicAlgorithm.AHD,
        )
        rgb = orientar_dng(rgb, orientacion)
    if list(rgb.shape[:2]) != list(dimensiones):
        raise ValueError("El revelado no conserva las dimensiones analizadas.")
    image = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR).astype(np.float32)
    image /= 65535
    return image


def cantidad_tareas_imagen(dimensiones, ancho, alto):
    """Limita lectores RAW simultáneos para reservar memoria a Qt y al codificador."""
    tareas = min(4, max(1, (os.cpu_count() or 1) // 4))
    try:
        if os.name == "nt":
            import ctypes

            class MemoryStatus(ctypes.Structure):
                _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
                    (clave, ctypes.c_ulonglong)
                    for clave in (
                        "total_phys",
                        "avail_phys",
                        "total_page",
                        "avail_page",
                        "total_virtual",
                        "avail_virtual",
                        "avail_extended",
                    )
                ]

            estado = MemoryStatus()
            estado.length = ctypes.sizeof(estado)
            if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(estado)):
                raise OSError("Memory status unavailable")
            disponibles = estado.avail_phys
        else:
            disponibles = os.sysconf("SC_AVPHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")
        estimado = dimensiones[0] * dimensiones[1] * 32 + ancho * alto * 24
        tareas = min(tareas, max(1, int(disponibles * 0.35 // estimado)))
    except (OSError, ValueError, AttributeError):
        tareas = min(tareas, 2)
    return tareas


def dibujar_imagen(raiz, fila, dimensiones, ajustes, previsualizacion=False, linear=None):
    """Remuestrea el original con la matriz efectiva y el encuadre de salida.

    Aplica el relleno explícito y, para diagnóstico, señala píxeles sin
    cobertura con la misma transformación que la imagen.
    """
    ancho, alto, _ = validar_ajustes(ajustes, dimensiones)
    ruta = ruta_verificada(raiz, fila)
    image = leer_lineal(ruta, dimensiones) if linear is None else linear
    ruta_verificada(raiz, fila)
    m = componer(matriz_efectiva(fila, ajustes), dimensiones, ajustes)
    # El relleno queda vacío aunque existan píxeles fuera del recorte elegido.
    cw, ch = ajustes["crop"][2:]
    image = cv2.warpAffine(
        image, m[:2], (cw, ch), flags=cv2.INTER_LANCZOS4, borderMode=cv2.BORDER_CONSTANT
    )
    np.clip(image, 0, 1, out=image)
    inferior = image < 0.018
    lineal_parte = image[inferior] * 4.5
    np.power(image, 0.45, out=image)
    image *= 1.099
    image -= 0.099
    image[inferior] = lineal_parte
    if previsualizacion:
        if alto != ch or ancho != cw:
            image = cv2.copyMakeBorder(
                image, 0, alto - ch, 0, ancho - cw, cv2.BORDER_CONSTANT, value=0
            )
        escala = min(1, 1000 / ancho, 700 / alto)
        pw, ph = max(1, round(ancho * escala)), max(1, round(alto * escala))
        image = cv2.resize(image, (pw, ph), interpolation=cv2.INTER_AREA)
        # La máscara usa la misma transformación; magenta señala zonas sin cobertura o relleno.
        sm = np.diag([pw / ancho, ph / alto, 1.0]) @ m
        mascara = cv2.warpAffine(
            np.ones(dimensiones, np.uint8), sm[:2], (pw, ph), flags=cv2.INTER_NEAREST
        )
        mascara[:, int(np.ceil(cw * pw / ancho)) :] = 0
        mascara[int(np.ceil(ch * ph / alto)) :, :] = 0
        pic = np.uint8(np.clip(image, 0, 1) * 255)
        pic[mascara == 0] = (150, 45, 190)
        return pic, float(np.mean(mascara == 0))
    np.clip(image, 0, 1, out=image)
    image *= 65535
    np.rint(image, out=image)
    image = image.astype("<u2")
    if alto != ch or ancho != cw:
        image = cv2.copyMakeBorder(image, 0, alto - ch, 0, ancho - cw, cv2.BORDER_CONSTANT, value=0)
    return np.ascontiguousarray(image)


def argumentos_codec(ajustes):
    """Construye los argumentos de códec del perfil elegido sin ejecutar FFmpeg."""
    _, codificador, pixeles, perfil, _ = CONFIGURACIONES_SALIDA[ajustes["preset"]]
    args = ["-c:v", codificador, "-threads", "8", "-pix_fmt", "+" + pixeles]
    if perfil is not None:
        args += [
            "-profile:v",
            perfil,
            "-alpha_bits",
            "0",
            "-bsf:v",
            "prores_metadata=color_primaries=bt709:color_trc=bt709:colorspace=bt709",
        ]
    elif codificador == "h264_nvenc":
        opciones = codificacion(ajustes)
        args += [
            "-preset",
            opciones["velocidad"],
            "-rc",
            "vbr",
            "-b:v",
            "0",
            "-cq",
            str(opciones["cq"]),
        ]
    else:
        opciones = codificacion(ajustes)
        args += ["-preset", opciones["velocidad"], "-crf", str(opciones["crf"])]
    return args


def argumentos_salida(ajustes):
    """Añade al códec los argumentos de píxel, color, contenedor y ausencia de audio."""
    pixeles = CONFIGURACIONES_SALIDA[ajustes["preset"]][2]
    return [
        "-vf",
        f"scale=in_range=full:out_range=tv:out_color_matrix=bt709:flags=accurate_rnd+full_chroma_int,format={pixeles},setsar=1,setparams=range=limited:color_primaries=bt709:color_trc=bt709:colorspace=bt709",
        *argumentos_codec(ajustes),
        "-color_primaries",
        "bt709",
        "-color_trc",
        "bt709",
        "-colorspace",
        "bt709",
        "-color_range",
        "tv",
        "-movflags",
        "+faststart+write_colr",
        "-an",
    ]


def ejecutar_comando(cmd, control, timeout=120):
    """Ejecuta un proceso cancelable sin shell y devuelve su salida binaria.

    Usa archivos temporales para evitar bloqueos de tuberías. Mata y espera
    el proceso si se cancela o agota el tiempo. Un código de salida no nulo
    se convierte en ValueError con el diagnóstico del programa.
    """
    comprobar_cancelacion(control)
    with tempfile.TemporaryFile() as salida, tempfile.TemporaryFile() as err:
        p = subprocess.Popen(cmd, stdout=salida, stderr=err, creationflags=OCULTO)
        instante = time.monotonic()
        try:
            while p.poll() is None:
                comprobar_cancelacion(control)
                if time.monotonic() - instante > timeout:
                    raise RuntimeError("Tiempo agotado al verificar el codificador o el archivo.")
                control.wait(0.05)
            salida.seek(0)
            err.seek(0)
            resultado = salida.read()
            error = err.read().decode(errors="replace")
            if p.returncode:
                raise ValueError(error[-3000:] or "FFmpeg no pudo completar la operación.")
            return resultado
        finally:
            if p.poll() is None:
                p.kill()
                p.wait()


def finalizar_codificador(p, control, progreso):
    """Espera el cierre del codificador e informa el tiempo transcurrido.

    El vaciado y la reorganización de MOV/MP4 no tienen un límite fijo
    ligado al tamaño. Mantiene la cancelación y propaga el fallo del proceso.
    """
    instante = time.monotonic()
    siguiente_aviso = 0.0
    while True:
        comprobar_cancelacion(control)
        if p.poll() is not None:
            break
        transcurrido = time.monotonic() - instante
        if transcurrido >= siguiente_aviso:
            progreso(
                90,
                f"Finalizando archivo de vídeo · {int(transcurrido)} s · puede tardar varios minutos según el tamaño y el disco…",
            )
            siguiente_aviso = transcurrido + 1
        control.wait(0.05)
    if p.returncode:
        raise RuntimeError("Falló el codificador.")
    return time.monotonic() - instante


def comprobar_exportacion(trabajo, ajustes, progreso=lambda *a: None, control=None):
    """Comprueba originales, decisiones, continuidad y compatibilidad del codificador.

    Genera y verifica una muestra temporal con FFmpeg y ffprobe. Devuelve
    un diagnóstico de dimensiones, cadencia, color y códec; no publica la
    salida definitiva ni cambia las opciones del operador.
    """
    control = control or threading.Event()
    comprobar_cancelacion(control)
    analisis, especificacion, filas = cargar_analisis(trabajo)
    dimensiones = especificacion["calibration"]["reference_meta"]["original_shape"]
    ancho, alto, fps = validar_ajustes(ajustes, dimensiones)
    if ajustes.get("run_hash") != especificacion["run_hash"]:
        raise ValueError("Los ajustes pertenecen a otro análisis.")
    if especificacion["selection"].get("step", 1) != 1:
        raise ValueError(
            "El análisis tiene muestreo espaciado. Analiza un intervalo continuo para exportar con cadencia completa."
        )
    ffmpeg, ffprobe = ejecutable("ffmpeg"), ejecutable("ffprobe")
    if not ffmpeg or not ffprobe:
        raise ValueError("FFmpeg y FFprobe deben estar disponibles en PATH.")
    incluidos = filas_seleccionadas(filas, ajustes)
    for i, fila in enumerate(filas):
        if i and fila["ordinal"] != filas[i - 1]["ordinal"] + 1:
            raise ValueError("Faltan fotogramas consecutivos en el análisis.")
    for fila in incluidos:
        comprobar_cancelacion(control)
        matriz_efectiva(fila, ajustes)
        ruta = ruta_verificada(especificacion["source_root"], fila)
        if (
            ruta.suffix.lower() != ".dng"
            or fila.get("metadata", {}).get("original_shape") != dimensiones
        ):
            raise ValueError("La secuencia necesita DNG Bayer con dimensiones constantes.")
    fuente = inspeccionar_dng(ruta_verificada(especificacion["source_root"], incluidos[0]))
    if fuente["shape"] != dimensiones:
        raise ValueError("Las dimensiones del DNG y del análisis no coinciden.")
    progreso(0, f"Comprobando codificador a {ancho} × {alto}, {fps} fps…")
    # Comprobar compatibilidad con el codificador instalado, sin imponer dimensiones pares a todos.
    with tempfile.TemporaryDirectory(prefix="bisagra-codec-") as temporal:
        muestra = Path(temporal) / ("probe" + CONFIGURACIONES_SALIDA[ajustes["preset"]][4])
        cmd = [
            ffmpeg,
            "-v",
            "error",
            "-nostdin",
            "-f",
            "lavfi",
            "-i",
            f"nullsrc=s={ancho}x{alto}:r={fps},format=bgr48le",
            "-frames:v",
            "1",
            *argumentos_salida(ajustes),
            str(muestra),
        ]
        try:
            ejecutar_comando(cmd, control)
            comprobacion = verificar_video(
                muestra, ajustes, ancho, alto, 1, ffmpeg, ffprobe, control
            )
        except ValueError as exc:
            pixeles = CONFIGURACIONES_SALIDA[ajustes["preset"]][2]
            codificador = CONFIGURACIONES_SALIDA[ajustes["preset"]][1]
            if "Unknown encoder" in str(exc) or "Encoder not found" in str(exc):
                raise ValueError(
                    f"FFmpeg no dispone de {codificador}. Selecciona otro codificador o instala una compilación que lo incluya.\n"
                    + str(exc)
                )
            sugerencia = ""
            if "not divisible by 2" in str(exc):
                sugerencia = f" Para esta salida prueba añadir {ancho % 2} px al borde derecho y {alto % 2} px al inferior, o recortar esos píxeles."
            raise ValueError(
                f"No es válida la combinación {ancho} × {alto}, {pixeles}, {fps} fps. "
                "Ajusta el recorte, añade un borde derecho/inferior o selecciona otro codificador explícitamente."
                + sugerencia
                + "\n"
                + str(exc)
            )
    return dict(
        width=ancho,
        height=alto,
        fps=str(fps),
        frames=len(incluidos),
        excluded=sum(r.get("review_decision", {}).get("action") == "exclude" for r in filas),
        source=fuente,
        color=COLOR,
        probe=comprobacion,
        encoder=CONFIGURACIONES_SALIDA[ajustes["preset"]][1],
        encoder_input_bits=8 if ajustes["preset"].startswith("h264") else 10,
        master_certified=False,
        ffmpeg_version=ejecutar_comando([ffmpeg, "-version"], control).decode().splitlines()[0],
    )


def verificar_video(ruta, ajustes, ancho, alto, fotogramas, ffmpeg, ffprobe, control):
    """Verifica resolución, códec, cadencia, color y todos los cuadros decodificados.

    Consulta ffprobe y decodifica con FFmpeg para detectar truncamientos
    o errores de lectura. Devuelve los metadatos comprobados; una diferencia
    respecto a la salida solicitada impide publicar el archivo.
    """
    datos = json.loads(
        ejecutar_comando(
            [
                ffprobe,
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_streams",
                "-show_format",
                "-of",
                "json",
                str(ruta),
            ],
            control,
            86400,
        )
    )
    if len(datos.get("streams", [])) != 1:
        raise ValueError("No hay una única pista de vídeo verificable.")
    s = datos["streams"][0]
    esperado_codec = "h264" if ajustes["preset"].startswith("h264") else "prores"
    permitidos = {
        "prores4444": ("yuv444p12le", "yuv444p10le"),
        "prores422hq": ("yuv422p10le",),
        "h264": ("yuv420p",),
        "h264_nvenc": ("yuv420p",),
    }
    if (
        (s["width"], s["height"]) != (ancho, alto)
        or s["codec_name"] != esperado_codec
        or s["pix_fmt"] not in permitidos[ajustes["preset"]]
    ):
        raise ValueError("El archivo no conserva resolución, códec o submuestreo solicitados.")
    if (
        not ajustes["preset"].startswith("h264")
        and s.get("profile") != {"prores4444": "4444", "prores422hq": "HQ"}[ajustes["preset"]]
    ):
        raise ValueError("El perfil ProRes no coincide.")
    if Fraction(s["avg_frame_rate"]) != Fraction(str(ajustes["fps"])):
        raise ValueError("La cantidad de fotogramas o la cadencia no coincide.")
    if s.get("sample_aspect_ratio") != "1:1" or any(
        s.get(k) != v
        for k, v in {
            "color_space": "bt709",
            "color_transfer": "bt709",
            "color_primaries": "bt709",
            "color_range": "tv",
        }.items()
    ):
        raise ValueError("Los metadatos de píxel o color no coinciden con BT.709 limitado.")
    decodificados = ejecutar_comando(
        [
            ffmpeg,
            "-v",
            "error",
            "-nostdin",
            "-xerror",
            "-err_detect",
            "explode",
            "-progress",
            "pipe:1",
            "-nostats",
            "-i",
            str(ruta),
            "-map",
            "0:v:0",
            "-fps_mode",
            "passthrough",
            "-f",
            "null",
            "-",
        ],
        control,
        86400,
    ).decode()
    conteos = [
        int(linea.split("=", 1)[1])
        for linea in decodificados.splitlines()
        if linea.startswith("frame=")
    ]
    if not conteos or conteos[-1] != fotogramas:
        raise ValueError("La cantidad de fotogramas decodificados no coincide.")
    s["nb_read_frames"] = conteos[-1]
    datos["decoded_frames_verified"] = conteos[-1]
    return datos


def exportar_video(trabajo, destino, ajustes, progreso=lambda *a: None, control=None):
    """Genera una salida verificada con el mismo motor compartido de los lotes."""
    return _exportar_destinos(trabajo, [(destino, ajustes)], progreso, control)[0]


def exportar_lote(trabajo, carpeta, nombre, ajustes, progreso=lambda *a: None, control=None):
    """Codifica varios formatos con una sola lectura y transformación de cada original."""
    planes = plan_exportacion(trabajo, ajustes, carpeta, nombre)
    analisis, especificacion, _ = cargar_analisis(trabajo)
    for plan in planes:
        destino_seguro(plan["destino"], especificacion["source_root"])
    fecha = planes[0]["fecha"]
    version = nombres_exportacion.reservar(
        ruta_ajustes(analisis).parent, carpeta, nombre, fecha, planes
    )
    planes = plan_exportacion(trabajo, ajustes, carpeta, nombre, fecha=fecha, version=version)
    destinos = [
        (
            p["destino"],
            dict(
                ajustes,
                preset=p["preset"],
                nomenclatura=dict(nombre_base=nombre, fecha=fecha, version=version),
            ),
        )
        for p in planes
    ]
    resultados = _exportar_destinos(trabajo, destinos, progreso, control)
    return dict(salidas=resultados, carpeta=str(Path(carpeta).resolve()))


def comprobar_lote(trabajo, ajustes, progreso=lambda *a: None, control=None):
    """Comprueba todos los codificadores elegidos antes de iniciar el lote."""
    return [
        comprobar_exportacion(trabajo, dict(ajustes, preset=s), progreso, control)
        for s in salidas_elegidas(ajustes)
    ]


def _exportar_destinos(trabajo, destinos, progreso, control):
    """Publica el lote solo después de verificar todas sus salidas temporales."""
    exportacion_instante = time.perf_counter()
    control = control or threading.Event()
    analisis, especificacion, filas = cargar_analisis(trabajo)
    salidas = []
    ocupadas = set()
    for destino, configuracion in destinos:
        destino = destino_seguro(destino, especificacion["source_root"])
        if destino.suffix.lower() != CONFIGURACIONES_SALIDA[configuracion["preset"]][4]:
            raise ValueError(
                "La extensión debe ser " + CONFIGURACIONES_SALIDA[configuracion["preset"]][4]
            )
        adjunto = destino.with_suffix(destino.suffix + ".json")
        huella = destino.with_suffix(destino.suffix + ".sha256")
        for archivo in (destino, adjunto, huella):
            clave = os.path.normcase(str(archivo.resolve()))
            if archivo.exists() or clave in ocupadas:
                raise FileExistsError(
                    "Elige archivos nuevos; no se sobrescriben exportaciones: " + str(archivo)
                )
            ocupadas.add(clave)
        temporal = destino.with_name(
            "." + destino.stem + "." + uuid.uuid4().hex + ".partial" + destino.suffix
        )
        salidas.append(
            dict(
                destino=destino,
                adjunto=adjunto,
                huella=huella,
                temporal=temporal,
                ajustes=configuracion,
            )
        )
    ajustes = salidas[0]["ajustes"]
    comprobacion_instante = time.perf_counter()
    for salida in salidas:
        salida["informe"] = comprobar_exportacion(trabajo, salida["ajustes"], progreso, control)
    informe = salidas[0]["informe"]
    comprobacion_segundos = time.perf_counter() - comprobacion_instante
    todos_filas = filas
    filas = filas_seleccionadas(filas, ajustes)
    for salida in salidas:
        salida["destino"].parent.mkdir(parents=True, exist_ok=True)
    registro = salidas[0]["temporal"].with_suffix(".log")
    ffmpeg, ffprobe = ejecutable("ffmpeg"), ejecutable("ffprobe")
    cmd = [
        ffmpeg,
        "-nostdin",
        "-n",
        "-filter_threads",
        "1",
        "-v",
        "error",
        "-f",
        "rawvideo",
        "-pixel_format",
        "bgr48le",
        "-video_size",
        f"{informe['width']}x{informe['height']}",
        "-framerate",
        informe["fps"],
        "-i",
        "pipe:0",
    ]
    for salida in salidas:
        cmd += ["-map", "0:v:0", *argumentos_salida(salida["ajustes"]), str(salida["temporal"])]
    dimensiones = especificacion["calibration"]["reference_meta"]["original_shape"]
    tareas = min(
        len(filas), cantidad_tareas_imagen(dimensiones, informe["width"], informe["height"])
    )
    rendimiento = {
        "render_workers": tareas,
        "preflight_seconds": comprobacion_segundos,
        "render_thread_seconds": 0.0,
        "pipe_write_seconds": 0.0,
    }
    detener = threading.Event()
    p = None
    publicados = []

    def watch():
        while not detener.wait(0.05):
            if control.is_set() and p is not None and p.poll() is None:
                detener_proceso(p)
                return

    try:
        with registro.open("wb") as err:
            p = subprocess.Popen(
                cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=err,
                creationflags=OCULTO,
                # Al cancelar no debe quedar un buffer Python intentando vaciar
                # datos hacia un codificador ya detenido durante stdin.close().
                bufsize=0,
            )
            observador = threading.Thread(target=watch, daemon=True)
            observador.start()
            try:
                abortar = threading.Event()
                generacion_instante = time.perf_counter()

                def prepare(fila):
                    comprobar_cancelacion(control)
                    comprobar_cancelacion(abortar)
                    instante = time.perf_counter()
                    image = dibujar_imagen(
                        especificacion["source_root"], fila, dimensiones, ajustes
                    )
                    comprobar_cancelacion(control)
                    comprobar_cancelacion(abortar)
                    return image, time.perf_counter() - instante

                grupo_tareas = ThreadPoolExecutor(max_workers=tareas)
                try:
                    for i, (image, segundos) in enumerate(
                        mapear_acotado(grupo_tareas, prepare, filas, tareas)
                    ):
                        comprobar_cancelacion(control)
                        rendimiento["render_thread_seconds"] += segundos
                        instante = time.perf_counter()
                        datos = memoryview(image).cast("B")
                        while datos:
                            comprobar_cancelacion(control)
                            escritos = p.stdin.write(datos)
                            if not escritos:
                                raise BrokenPipeError("El codificador cerró su entrada.")
                            datos = datos[escritos:]
                        rendimiento["pipe_write_seconds"] += time.perf_counter() - instante
                        transcurrido = time.perf_counter() - generacion_instante
                        fps = (i + 1) / max(0.001, transcurrido)
                        progreso(
                            round((i + 1) / len(filas) * 90),
                            f"Exportando {len(salidas)} salida(s): {i + 1}/{len(filas)} cuadros · {fps:.2f} fps · aprox. {(len(filas) - i - 1) / fps / 60:.1f} min restantes",
                        )
                finally:
                    abortar.set()
                    grupo_tareas.shutdown(wait=True, cancel_futures=True)
                rendimiento["render_and_pipe_seconds"] = time.perf_counter() - generacion_instante
                p.stdin.close()
                rendimiento["encoder_finalize_seconds"] = finalizar_codificador(
                    p, control, progreso
                )
            finally:
                # Esperar al observador antes de terminar el proceso evita que
                # dos taskkill compitan por el lanzador y dejen su hijo vivo.
                detener.set()
                observador.join(timeout=12)
                if p.poll() is None:
                    detener_proceso(p)
                    p.wait()
                if not p.stdin.closed:
                    try:
                        p.stdin.close()
                    except BrokenPipeError:
                        pass
        comprobar_cancelacion(control)
        progreso(92, "Verificando FFprobe y decodificación completa…")
        verificacion_instante = time.perf_counter()
        for numero, salida in enumerate(salidas):
            progreso(92 + round(numero / len(salidas) * 6), "Verificando " + salida["destino"].name)
            salida["comprobacion"] = verificar_video(
                salida["temporal"],
                salida["ajustes"],
                informe["width"],
                informe["height"],
                len(filas),
                ffmpeg,
                ffprobe,
                control,
            )
            with salida["temporal"].open("rb") as archivo:
                resumen = hashlib.sha256()
                while bloque := archivo.read(1024 * 1024):
                    comprobar_cancelacion(control)
                    resumen.update(bloque)
                salida["sha256"] = resumen.hexdigest()
        rendimiento["verify_seconds"] = time.perf_counter() - verificacion_instante
        rendimiento["total_seconds"] = time.perf_counter() - exportacion_instante
        rendimiento["overall_frames_per_second"] = len(filas) / max(
            0.001, rendimiento["total_seconds"]
        )
        manifiesto_comun = dict(
            schema=1,
            run_hash=especificacion["run_hash"],
            analysis=str(analisis.resolve()),
            performance=rendimiento,
            decode_test="all frames; single FFmpeg decode with -xerror -err_detect explode and verified frame count",
            geometria="crop @ canvas_axis_mirrors @ rotation_about_reference_pixel_center @ source_to_reference; one Lanczos4 resampling; black padding",
            source_mapping=[
                dict(
                    output_index=i,
                    ordinal=r["ordinal"],
                    source=r["source"],
                    stabilized=r["status"] == "accepted"
                    and r.get("matrix_source_to_reference_original") is not None,
                    review_decision=r.get("review_decision"),
                )
                for i, r in enumerate(filas)
            ],
            excluded=[
                dict(source=r["source"], ordinal=r["ordinal"], decision=r["review_decision"])
                for r in todos_filas
                if r.get("review_decision", {}).get("action") == "exclude"
            ],
            effective_depth_note="prores_ks receives 10-bit YUV; a 12-bit decoded 4444 container does not restore sensor precision",
            ejecutar_comando=cmd,
            settings_digest=huella_datos(ajustes),
            batch_outputs=[s["destino"].name for s in salidas],
            sample=ajustes.get("muestra"),
        )
        comprobar_cancelacion(control)
        resultados = []
        for salida in salidas:
            comprobar_cancelacion(control)
            manifiesto = dict(
                manifiesto_comun,
                settings=salida["ajustes"],
                comprobar_exportacion=salida["informe"],
                verification=salida["comprobacion"],
                settings_digest=huella_datos(salida["ajustes"]),
                sha256=salida["sha256"],
            )
            # Las reservas exclusivas impiden sobrescribir archivos creados durante la codificación.
            for archivo in (salida["destino"], salida["adjunto"], salida["huella"]):
                with archivo.open("xb"):
                    pass
                publicados.append(archivo)
            guardar_json_atomico(salida["adjunto"], manifiesto)
            salida["huella"].write_text(
                salida["sha256"] + "  " + salida["destino"].name + "\n", encoding="utf-8"
            )
            os.replace(salida["temporal"], salida["destino"])
            resultados.append(
                dict(
                    file=str(salida["destino"]),
                    manifest=str(salida["adjunto"]),
                    sha256=str(salida["huella"]),
                    informe=salida["informe"],
                )
            )
        progreso(100, f"{len(resultados)} archivo(s) exportados y verificados.")
        return resultados
    except Exception as exc:
        for archivo in reversed(publicados):
            archivo.unlink(missing_ok=True)
        comprobar_cancelacion(control)
        detalle = registro.read_text(errors="replace")[-2500:] if registro.exists() else ""
        raise RuntimeError(str(exc) + ("\n" + detalle if detalle else "")) from exc
    finally:
        for salida in salidas:
            eliminar_temporal(salida["temporal"])
        eliminar_temporal(registro)


def guardar_ajustes(trabajo, ajustes):
    """Guarda los ajustes de exportación asociados al análisis."""
    analisis, especificacion, _ = cargar_analisis(trabajo)
    validar_ajustes(ajustes, especificacion["calibration"]["reference_meta"]["original_shape"])
    salidas_elegidas(ajustes)
    if ajustes["run_hash"] != especificacion["run_hash"]:
        raise ValueError("Ajustes de otro análisis.")
    guardar_json_atomico(ruta_ajustes(analisis), ajustes)


def ruta_ajustes(analisis):
    """Obtiene la ruta del archivo de ajustes de vídeo dentro del trabajo."""
    return (analisis.parent if analisis.name == "analysis" else analisis) / "export_settings.json"


def cargar_ajustes(trabajo):
    """Carga los ajustes guardados o propone valores iniciales para el análisis."""
    base = ajustes_iniciales(trabajo)
    analisis, _, _ = cargar_analisis(trabajo)
    ruta = ruta_ajustes(analisis)
    if ruta.exists():
        guardado = json.loads(ruta.read_text(encoding="utf-8"))
        if guardado.get("run_hash") != base["run_hash"]:
            raise ValueError("Ajustes guardados de otro análisis.")
        base.update(guardado)
    return base
