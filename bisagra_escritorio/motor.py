"""Detección de propuestas y adaptación del motor al trabajo de escritorio.

Una propuesta todavía necesita selección o confirmación del operador.
El análisis de cada fotograma delega en bisagra; estabilizacion.py coordina
el guardado por bloques, la pausa y la reanudación del trabajo.
"""

import os
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np

from bisagra.detectores import calibrar_referencia, lados_recortados, localizar
from bisagra.entrada_salida import (
    inventario,
    leer_analisis,
)
from bisagra.geometria import ajustar_geometria, convertir_resultado, diagnostico_contenido
from bisagra.perfiles import PREDETERMINADOS
from bisagra_escritorio.herramientas_video import ejecutable

OCULTO = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def detectar_equipo():
    """Consulta CPU, GPU NVIDIA y codificador disponible para proponer concurrencia.

    Las consultas externas tienen tiempo límite. Si la GPU o NVENC no
    están disponibles, conserva el codificador de CPU; no modifica ajustes.
    """
    gpu = "No detectada"
    codificador = "libx264"
    try:
        gpu = (
            subprocess.check_output(
                ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader"],
                creationflags=OCULTO,
                timeout=5,
            )
            .decode()
            .strip()
        )
    except (OSError, subprocess.SubprocessError):
        pass
    ffmpeg = ejecutable("ffmpeg")
    if ffmpeg:
        try:
            prueba = subprocess.run(
                [
                    ffmpeg,
                    "-v",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    "color=size=256x256:rate=24",
                    "-frames:v",
                    "2",
                    "-c:v",
                    "h264_nvenc",
                    "-f",
                    "null",
                    "-",
                ],
                capture_output=True,
                creationflags=OCULTO,
                timeout=15,
            )
            if prueba.returncode == 0:
                codificador = "h264_nvenc"
        except (OSError, subprocess.SubprocessError):
            pass
    return {
        "logical_cpus": os.cpu_count() or 1,
        "gpu": gpu,
        "encoder": codificador,
        "ffmpeg": ffmpeg,
        "recommended_workers": min(8, max(1, (os.cpu_count() or 2) // 2)),
    }


def comprobar_cancelacion(control):
    """Interrumpe el trabajo si el evento compartido solicitó cancelación."""
    if control.is_set():
        raise InterruptedError("Trabajo detenido; los bloques terminados permanecen guardados.")


def leer_verificado(raiz, entrada, ancho=1200):
    """Lee una imagen de análisis comprobando tamaño y fecha antes y después."""
    ruta = Path(raiz) / entrada["name"]
    s = ruta.stat()
    if s.st_size != entrada["size"] or s.st_mtime_ns != entrada["mtime_ns"]:
        raise ValueError("El original cambió: " + entrada["name"])
    resultado = leer_analisis(ruta, ancho)
    s = ruta.stat()
    if s.st_size != entrada["size"] or s.st_mtime_ns != entrada["mtime_ns"]:
        raise ValueError("El original cambió al leerlo: " + entrada["name"])
    return resultado


def leer_preparado(raiz, entrada, ancho=1200, preparacion=None):
    """Lee un original verificado y aplica la preparación de intensidad solicitada."""
    from bisagra.preparacion import preparar_imagen

    g, meta = leer_verificado(raiz, entrada, ancho)
    return preparar_imagen(g, preparacion), meta


def validar_zonas_fisicas(zonas):
    """Valida entre una y dieciséis zonas normalizadas declaradas por el operador.

    None permite la búsqueda predeterminada. Una lista vacía es un error,
    no una selección implícita de toda la imagen. Devuelve listas nuevas.
    """
    if zonas is None:
        return None
    if not isinstance(zonas, (list, tuple)) or not 1 <= len(zonas) <= 16:
        raise ValueError("Dibuja entre una y dieciséis zonas sobre el soporte físico.")
    resultado = []
    for zona in zonas:
        if not isinstance(zona, (list, tuple)) or len(zona) != 4:
            raise ValueError("Cada zona física necesita cuatro coordenadas normalizadas.")
        try:
            valores = np.array(zona, dtype=float)
        except (ValueError, TypeError):
            raise ValueError("Coordenadas de zona física inválidas.") from None
        if not np.isfinite(valores).all():
            raise ValueError("Coordenadas de zona física inválidas.")
        x0, y0, x1, y1 = valores
        if not 0 <= x0 < x1 <= 1 or not 0 <= y0 < y1 <= 1:
            raise ValueError("La zona física debe quedar dentro del fotograma.")
        resultado.append(valores.tolist())
    return resultado


def candidatas(g, formato_pelicula, zonas_fisicas=None):
    """Propone anclas por forma y posición, sin afirmar que sean referencias físicas.

    Explora ambas polaridades y varios umbrales. Las zonas del operador
    seleccionan contornos sobre la imagen intacta; recortarla antes crearía
    falsas esquinas. Devuelve hasta dieciséis propuestas calibrables.
    """
    zonas_fisicas = validar_zonas_fisicas(zonas_fisicas)
    H, W = g.shape
    vistas = []
    resultado = []
    for polaridad in ["bright", "dark"]:
        imagen = g if polaridad == "bright" else 1 - g
        lo, hi = np.percentile(imagen, [5, 99.8])
        if hi - lo < 0.05:
            continue
        for nivel in [0.5, 0.65, 0.8, 0.35, 0.7, 0.75, 0.85, 0.9, 0.95]:
            mascara = np.uint8(imagen > lo + (hi - lo) * nivel) * 255
            contornos, _ = cv2.findContours(mascara, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            for c in contornos:
                x, y, w, h = cv2.boundingRect(c)
                cx = x + w / 2
                cy = y + h / 2
                if min(w, h) < 12 or not 0.2 < w / h < 5 or cv2.contourArea(c) < 0.75 * w * h:
                    continue
                if w * h > 0.09 * W * H:
                    continue
                lados = lados_recortados(x, y, w, h, g.shape)
                if (
                    len(lados) > 2
                    or {"left", "right"} <= set(lados)
                    or {"top", "bottom"} <= set(lados)
                ):
                    continue
                alcance = None
                if zonas_fisicas is not None:
                    # Buscar contornos en la imagen intacta: cortar o enmascarar
                    # la zona fabricaría esquinas en su límite.
                    alcance = next(
                        (
                            z
                            for z in zonas_fisicas
                            if x >= z[0] * W
                            and y >= z[1] * H
                            and x + w <= z[2] * W
                            and y + h <= z[3] * H
                        ),
                        None,
                    )
                    if alcance is None:
                        continue
                elif not (
                    cx < 0.24 * W
                    or cx > 0.76 * W
                    or cy < 0.18 * H
                    or cy > 0.82 * H
                    or (formato_pelicula == "9.5mm" and 0.4 * W < cx < 0.6 * W)
                ):
                    continue
                if any(np.hypot(cx - a, cy - b) < 0.3 * min(w, h) for a, b in vistas):
                    continue
                margen_x = max(18, w * 0.7)
                margen_y = max(18, h * 0.65)
                zona = [
                    max(0, (x - margen_x) / W),
                    max(0, (y - margen_y) / H),
                    min(1, (x + w + margen_x) / W),
                    min(1, (y + h + margen_y) / H),
                ]
                a = {
                    "id": f"auto_{len(resultado) + 1}",
                    "kind": "perforation",
                    "polarity": polaridad,
                    "roi": zona,
                    "search_halo": True,
                }
                if alcance is not None:
                    # La zona selecciona el contorno en la referencia; no recorta
                    # su contexto de calibración ni limita su movimiento posterior.
                    # Usar search_roi aquí desactivaría también la recuperación
                    # de saltos de transporte que conserva el detector automático.
                    a["physical_search_zone"] = alcance
                try:
                    informacion, plantilla = calibrar_referencia(g, a)
                except ValueError:
                    continue
                # Una zona amplia no debe calibrar otra perforación cercana sin advertirlo.
                if informacion.get("partial_calibration"):
                    vx, vy, vw, vh = informacion["visible_hole_box"]
                    centro = (vx + vw / 2, vy + vh / 2)
                else:
                    centro = informacion["center"]
                if np.hypot(cx - centro[0], cy - centro[1]) > 0.3 * min(w, h):
                    continue
                if any(
                    np.hypot(centro[0] - vx, centro[1] - vy) < 0.3 * min(w, h) for vx, vy in vistas
                ):
                    continue
                vistas.append(tuple(centro))
                resultado.append((a, informacion, plantilla))
                if len(resultado) >= 16:
                    return resultado
    return resultado


def indices_muestra(inicio_tramo, cantidad, indice_referencia=None):
    """Elige índices repartidos por el tramo o próximos a una referencia explícita."""
    if indice_referencia is None:
        return np.unique(
            np.linspace(inicio_tramo, inicio_tramo + cantidad - 1, min(12, cantidad), dtype=int)
        ).tolist()
    amplitud = min(cantidad, 48)
    inicio = max(
        inicio_tramo, min(indice_referencia - amplitud // 2, inicio_tramo + cantidad - amplitud)
    )
    return sorted(
        set(
            np.linspace(inicio, inicio + amplitud - 1, min(11, amplitud), dtype=int).tolist()
            + [indice_referencia]
        )
    )


def preparar_referencias_manuales(
    raiz, formato_pelicula, indice_referencia, preparacion, progreso, control
):
    """Prepara la imagen e inventario para dibujar referencias sin detección previa."""
    archivos = inventario(raiz)
    if len(archivos) < 3:
        raise ValueError("Selecciona al menos 3 fotogramas dentro de la secuencia.")
    if not 0 <= indice_referencia < len(archivos):
        raise ValueError("Fotograma de referencia fuera de la secuencia.")
    comprobar_cancelacion(control)
    g, meta = leer_preparado(raiz, archivos[indice_referencia], preparacion=preparacion)
    comprobar_cancelacion(control)
    return {
        "root": str(Path(raiz).resolve()),
        "files": archivos,
        "reference_index": indice_referencia,
        "proposals": [],
        "image": g,
        "meta": meta,
        "preparacion_imagen": preparacion,
        "sample_indices": indices_muestra(0, len(archivos), indice_referencia),
        "format": formato_pelicula,
        "start": 0,
        "count": len(archivos),
        "reference_chosen": True,
    }


def detectar(
    raiz,
    inicio,
    cantidad,
    formato_pelicula,
    tareas,
    progreso,
    control,
    indice_referencia=None,
    preparacion=None,
    zonas_fisicas=None,
    comparar_vecinos=False,
):
    """Evalúa propuestas físicas y devuelve la referencia efectiva para su selección.

    Puede comparar referencias vecinas si se solicita. La propuesta conserva
    los índices pedidos y elegidos; el operador puede verificar cuál se usó.
    Las muestras comprueban coherencia antes de proponer un conjunto.
    """
    cv2.setNumThreads(1)
    zonas_fisicas = validar_zonas_fisicas(zonas_fisicas)
    if not isinstance(comparar_vecinos, bool):
        raise ValueError("La comparación de referencias debe estar activada o desactivada.")
    comprobar_cancelacion(control)
    archivos = inventario(raiz)
    if cantidad is None:
        inicio, cantidad = 0, len(archivos)
    if inicio < 0 or cantidad < 3 or inicio + cantidad > len(archivos):
        raise ValueError("Selecciona al menos 3 fotogramas dentro de la secuencia.")
    if indice_referencia is not None:
        if not inicio <= indice_referencia < inicio + cantidad:
            raise ValueError(
                "El fotograma de referencia debe pertenecer al intervalo seleccionado."
            )
        # Validar la referencia localmente; un empalme lejano no debe impedir su calibración.
    # Tres opciones como máximo. La referencia solicitada gana los empates;
    # una mejor vecina se muestra y se registra, nunca se sustituye en silencio.
    referencias = [indice_referencia] if indice_referencia is not None else None
    if referencias is not None and comparar_vecinos:
        referencias += [
            i
            for i in (indice_referencia - 1, indice_referencia + 1)
            if inicio <= i < inicio + cantidad
        ]
    indices = indices_muestra(inicio, cantidad, indice_referencia)
    if referencias is not None:
        indices = sorted(set(indices + referencias))

    def read(i):
        comprobar_cancelacion(control)
        return i, leer_preparado(raiz, archivos[i], preparacion=preparacion)

    with ThreadPoolExecutor(max_workers=tareas) as grupo_tareas:
        muestras = dict(grupo_tareas.map(read, indices))
    mejor = None
    ajustes = {**PREDETERMINADOS, "model": "physical-auto"}
    # Probar varias referencias posibles; el primer cuadro podría estar dañado.
    referencias = (
        referencias if referencias is not None else list(dict.fromkeys(indices[:3] + indices[-2:]))
    )
    comparacion = []
    for n, i in enumerate(referencias):
        comprobar_cancelacion(control)
        g, metadatos = muestras[i]
        propuestas = []
        for referencia, informacion, plantilla in candidatas(g, formato_pelicula, zonas_fisicas):
            comprobar_cancelacion(control)
            obs = [
                localizar(s[0], plantilla, informacion, ajustes)
                if s[0].shape == g.shape
                else {"valid": False}
                for s in muestras.values()
            ]
            validos = [o for o in obs if o["valid"]]
            cobertura = len(validos) / len(muestras)
            if cobertura < 0.75:
                continue
            propuestas.append(
                {
                    "anchor": referencia,
                    "calibration": informacion,
                    "coverage": cobertura,
                    "quality": float(np.median([o["quality"] for o in validos])),
                    "observations": obs,
                }
            )
        propuestas.sort(key=lambda a: (a["coverage"], a["quality"]), reverse=True)
        # Las anclas distintas deben apoyar una traslación común en la mayoría de las muestras.
        seleccionados = []
        for p in propuestas:
            if not seleccionados:
                seleccionados.append(p)
                continue
            pares = [
                (a, b)
                for a, b in zip(seleccionados[0]["observations"], p["observations"])
                if a["valid"] and b["valid"]
            ]
            acuerdos = [ajustar_geometria([a, b], g.shape, ajustes) for a, b in pares]
            if (
                acuerdos
                and np.mean(
                    [
                        r["status"] == "accepted" and r.get("inlier_anchors") == [0, 1]
                        for r in acuerdos
                    ]
                )
                >= 0.75
            ):
                seleccionados.append(p)
        puntuacion = (sum(p["coverage"] for p in seleccionados[:8]), len(seleccionados))
        comparacion.append(
            {
                "index": i,
                "repeatable_references": len(seleccionados[:8]),
                "coverage_sum": float(puntuacion[0]),
            }
        )
        if seleccionados and (mejor is None or puntuacion > mejor[0]):
            mejor = (puntuacion, i, seleccionados[:8], g, metadatos)
        progreso(
            round((n + 1) / len(referencias) * 100),
            "Comprobando perforaciones del fotograma de referencia…",
        )
    if mejor is None:
        raise ValueError(
            "No se encontraron referencias físicas suficientemente repetibles. Puedes dibujar los recuadros sobre las perforaciones en Fuente o probar otro fotograma con contorno que observe ambos ejes, aunque esté cortado por el sensor. No se utilizará la escena como sustituto."
        )
    _, index, seleccionados, g, metadatos = mejor
    for p in seleccionados:
        p.pop("observations")
    from .previsualizacion import vista_original

    imagen_visor, _ = vista_original(raiz, archivos[index], g.shape[1], leer_verificado)
    return {
        "root": str(Path(raiz).resolve()),
        "files": archivos,
        "reference_index": index,
        "proposals": seleccionados,
        "image": g,
        "meta": metadatos,
        "display_image": imagen_visor,
        "preparacion_imagen": preparacion,
        "sample_indices": indices,
        "format": formato_pelicula,
        "start": inicio,
        "count": cantidad,
        "reference_chosen": indice_referencia is not None,
        "reference_selection": {
            "requested_index": indice_referencia,
            "selected_index": index,
            "compare_neighbors": comparar_vecinos,
            "physical_zones": zonas_fisicas,
            "trials": comparacion,
        },
    }


def validar_ediciones(propuesta, progreso, control):
    """Vuelve a calibrar las anclas editadas y comprueba su coherencia en las muestras."""
    import copy

    actualizado = copy.deepcopy(propuesta)
    pendientes = [i for i, p in enumerate(actualizado["proposals"]) if p.get("manual_pending")]
    for i in pendientes:
        comprobar_cancelacion(control)
        referencia = actualizado["proposals"][i]["anchor"]
        if "polarity" not in referencia:
            errores = []
            for polaridad in ("bright", "dark"):
                try:
                    calibrar_referencia(actualizado["image"], {**referencia, "polarity": polaridad})
                    referencia["polarity"] = polaridad
                    break
                except ValueError as error:
                    errores.append(str(error))
            else:
                raise ValueError(
                    f"Referencia {i + 1}: no se encuentra una perforación en el recuadro. Ajusta sus esquinas e inténtalo de nuevo. "
                    + errores[-1]
                )
    for n, i in enumerate(pendientes):
        try:
            actualizado = revalidar_region(
                actualizado,
                i,
                actualizado["proposals"][i]["anchor"]["roi"],
                lambda porcentaje, texto: progreso(
                    round((n + porcentaje / 100) * 100 / len(pendientes)), texto
                ),
                control,
            )
        except ValueError as error:
            raise ValueError(
                f"Referencia {i + 1}: {error} Los recuadros editados se conservan para que puedas corregirlos."
            ) from error
    return actualizado


def revalidar_region(propuesta, indice, region, progreso, control):
    """Valida una región editada manteniendo la identidad de la propuesta."""
    import copy

    actualizado = copy.deepcopy(propuesta)
    original = actualizado["proposals"][indice]
    referencia = {**original["anchor"], "roi": region}
    informacion, plantilla = calibrar_referencia(actualizado["image"], referencia)
    observaciones = []
    muestras = []
    ajustes = {**PREDETERMINADOS, "model": "physical-auto"}
    for n, i in enumerate(actualizado["sample_indices"]):
        comprobar_cancelacion(control)
        imagen, _ = leer_preparado(
            actualizado["root"],
            actualizado["files"][i],
            preparacion=actualizado.get("preparacion_imagen"),
        )
        muestras.append(imagen)
        observaciones.append(
            localizar(imagen, plantilla, informacion, ajustes)
            if imagen.shape == actualizado["image"].shape
            else {"valid": False}
        )
        progreso(
            round((n + 1) * 100 / len(actualizado["sample_indices"])),
            "Comprobando la zona ajustada en las muestras…",
        )
    validos = [o for o in observaciones if o["valid"]]
    cobertura = len(validos) / len(observaciones)
    if cobertura < 0.75:
        raise ValueError(
            "La zona ajustada no se reconoce en al menos el 75 % de las muestras. Se conserva la referencia anterior."
        )
    for j, otra in enumerate(actualizado["proposals"]):
        if j == indice:
            continue
        otra_informacion, otra_plantilla = calibrar_referencia(actualizado["image"], otra["anchor"])
        otra_obs = [
            localizar(imagen, otra_plantilla, otra_informacion, ajustes)
            if imagen.shape == actualizado["image"].shape
            else {"valid": False}
            for imagen in muestras
        ]
        pares = [(a, b) for a, b in zip(observaciones, otra_obs) if a["valid"] and b["valid"]]
        acuerdos = [
            ajustar_geometria([a, b], actualizado["image"].shape, ajustes) for a, b in pares
        ]
        if (
            not acuerdos
            or np.mean(
                [r["status"] == "accepted" and r.get("inlier_anchors") == [0, 1] for r in acuerdos]
            )
            < 0.75
        ):
            raise ValueError(
                "La zona ajustada no coincide con el movimiento de las otras referencias. Se conserva la referencia anterior."
            )
    actualizado["proposals"][indice] = {
        "anchor": referencia,
        "calibration": informacion,
        "coverage": cobertura,
        "quality": float(np.median([o["quality"] for o in validos])),
        "observations": observaciones,
    }
    if "display_roi" in original:
        actualizado["proposals"][indice]["display_roi"] = original["display_roi"]
    return actualizado


def informacion_secuencia(raiz):
    """Devuelve inventario y datos de lectura del fotograma de referencia elegido."""
    archivos = inventario(raiz)
    return {"root": str(Path(raiz).resolve()), "files": archivos}


def bloques_referencia(inicio, cantidad, referencia, block_size=32):
    """Agrupa los recuadros físicos para dibujarlos sobre una vista de comparación."""
    if cantidad < 1:
        raise ValueError("El intervalo debe incluir al menos un fotograma.")
    referencia = max(inicio, min(referencia, inicio + cantidad - 1))
    pivote = (referencia - inicio) // block_size
    total = (cantidad + block_size - 1) // block_size
    for bloque in [pivote, *range(pivote - 1, -1, -1), *range(pivote + 1, total)]:
        lo = inicio + bloque * block_size
        hi = min(inicio + cantidad, lo + block_size)
        if bloque == pivote:
            indices = list(range(referencia, lo - 1, -1)) + list(range(referencia + 1, hi))
        elif bloque < pivote:
            indices = list(range(hi - 1, lo - 1, -1))
        else:
            indices = list(range(lo, hi))
        yield bloque, indices


def par_comparativo(g, fila, dimensiones):
    # La función también admite diagnósticos monocromos. Los visores suministran
    # píxeles BGR de visualización, separados de la imagen preparada para medir.
    """Compone la vista original y estabilizada con sus anotaciones de diagnóstico."""
    antes = (
        cv2.cvtColor(np.uint8(np.clip(g, 0, 1) ** (1 / 2.2) * 255), cv2.COLOR_GRAY2BGR)
        if g.ndim == 2
        else g
    )
    despues = (
        cv2.warpAffine(
            antes,
            np.asarray(fila["matrix"], np.float32)[:2],
            (dimensiones[1], dimensiones[0]),
            flags=cv2.INTER_LANCZOS4,
        )
        if fila["status"] == "accepted"
        else antes
    )
    w = 720
    h = round(dimensiones[0] * w / dimensiones[1] / 2) * 2
    pair = np.concatenate([cv2.resize(antes, (w, h)), cv2.resize(despues, (w, h))], axis=1)
    pair = cv2.copyMakeBorder(pair, 36, 0, 0, 0, cv2.BORDER_CONSTANT, value=(15, 20, 24))
    cv2.putText(
        pair,
        "ORIGINAL | " + fila["source"]["name"],
        (12, 25),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.5,
        (230, 230, 230),
        1,
    )
    etiqueta = "ESTABILIZADO" if fila["status"] == "accepted" else "SIN CORRECCION - REVISAR"
    cv2.putText(
        pair,
        etiqueta,
        (w + 12, 25),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.5,
        (120, 230, 180) if fila["status"] == "accepted" else (80, 160, 255),
        1,
    )
    return pair


class Video:
    """Escritor de vídeo de diagnóstico mediante FFmpeg, con cancelación compartida."""

    def __init__(self, ruta, dimensiones, fps, equipo, control=None, timeout=60):
        if not equipo["ffmpeg"]:
            raise ValueError("FFmpeg no está disponible para generar la previsualización.")
        self.path = Path(ruta)
        self.log = self.path.with_suffix(".log").open("wb")
        codec = ["-c:v", equipo["encoder"]] + (
            ["-preset", "p4", "-cq", "20"]
            if equipo["encoder"] == "h264_nvenc"
            else ["-preset", "fast", "-crf", "20", "-threads", "4"]
        )
        self.process = subprocess.Popen(
            [
                equipo["ffmpeg"],
                "-y",
                "-v",
                "error",
                "-f",
                "rawvideo",
                "-pix_fmt",
                "bgr24",
                "-s",
                f"{dimensiones[1]}x{dimensiones[0]}",
                "-r",
                str(fps),
                "-i",
                "pipe:0",
                "-an",
                *codec,
                "-pix_fmt",
                "yuv420p",
                "-movflags",
                "+faststart",
                str(ruta),
            ],
            stdin=subprocess.PIPE,
            stderr=self.log,
            stdout=subprocess.DEVNULL,
            creationflags=OCULTO,
        )
        self.cancelacion = control
        self.timeout = timeout
        self.activity = time.monotonic()
        self.stopped = threading.Event()
        self.timed_out = False
        self.closed = False

        def watch():
            while not self.stopped.wait(0.1):
                if self.process.poll() is not None:
                    return
                if (
                    self.cancelacion is not None and self.cancelacion.is_set()
                ) or time.monotonic() - self.activity > self.timeout:
                    self.timed_out = not (
                        self.cancelacion is not None and self.cancelacion.is_set()
                    )
                    self.process.kill()
                    return

        self.watchdog = threading.Thread(target=watch, daemon=True)
        self.watchdog.start()

    def write(self, pair):
        try:
            self.process.stdin.write(pair.tobytes())
            self.activity = time.monotonic()
        except (BrokenPipeError, OSError):
            if self.cancelacion is not None:
                comprobar_cancelacion(self.cancelacion)
            raise RuntimeError(
                "El codificador de la comparación se detuvo. Las matrices permanecen guardadas."
            )

    def close(self, abort=False):
        if self.closed:
            return
        self.closed = True
        if abort:
            self.process.terminate()
        self.activity = time.monotonic()
        try:
            try:
                self.process.stdin.close()
            except (BrokenPipeError, OSError):
                pass
            try:
                codigo = self.process.wait(timeout=self.timeout)
            except subprocess.TimeoutExpired:
                self.timed_out = True
                self.process.kill()
                self.process.wait()
                codigo = -1
        finally:
            self.stopped.set()
            self.watchdog.join(timeout=2)
            self.log.close()
        if not abort:
            if self.cancelacion is not None:
                comprobar_cancelacion(self.cancelacion)
            if self.timed_out:
                raise RuntimeError(
                    "FFmpeg no respondió al codificar la comparación. Las medidas están guardadas; puedes continuar sin vídeo y preparar la comparación en CPU."
                )
            if codigo:
                raise RuntimeError(
                    "Falló la comparación. Consulta " + str(self.path.with_suffix(".log"))
                )


def analizar_fotograma(args):
    """Calcula una medida física y una comparación opcional de un único original.

    Verifica identidad y geometría de la imagen; convierte el ajuste a
    píxeles originales y registra tiempos y causas de revisión. Devuelve
    (fila, comparación), sin guardar el bloque del análisis.
    """
    raiz, entrada, ordinal, cal, perfil, referencia, plantillas, control = args[:8]
    crear_previsualizacion = args[8] if len(args) > 8 else True
    comprobar_cancelacion(control)
    instante = time.perf_counter()
    g, metadatos = leer_preparado(
        raiz, entrada, perfil["settings"]["max_width"], perfil.get("preparacion_imagen")
    )
    lectura_segundos = time.perf_counter() - instante
    registro_instante = time.perf_counter()
    diagnostico_segundos = 0
    fila = {
        "ordinal": ordinal,
        "source": entrada,
        "metadata": metadatos,
        "status": "review",
        "reason": "geometry_changed_requires_new_capture_calibration",
        "matrix": None,
        "matrix_source_to_reference_original": None,
        "warnings": [],
    }
    if (
        metadatos["original_shape"] == cal["reference_meta"]["original_shape"]
        and g.shape == referencia.shape
    ):
        observaciones = [
            localizar(g, p, a, perfil["settings"])
            for p, a in zip(plantillas, cal.get("_prepared_anchors", cal["anchors"]))
        ]
        fila.update(
            convertir_resultado(
                ajustar_geometria(observaciones, g.shape, perfil["settings"]),
                observaciones,
                metadatos,
                cal["reference_meta"],
            )
        )
        fila["anchors"] = observaciones
        diagnostico_instante = time.perf_counter()
        fila["content"] = diagnostico_contenido(referencia, g, perfil["settings"]["content_roi"])
        diagnostico_segundos = time.perf_counter() - diagnostico_instante
    registro_segundos = time.perf_counter() - registro_instante - diagnostico_segundos
    previsualizacion_instante = time.perf_counter()
    from .previsualizacion import par_original

    pair = par_original(raiz, fila, referencia.shape) if crear_previsualizacion else None
    fila["timings"] = {
        "read": lectura_segundos,
        "registration": registro_segundos,
        "diagnostic": diagnostico_segundos,
        "preview": time.perf_counter() - previsualizacion_instante,
    }
    fila["seconds"] = time.perf_counter() - instante
    return fila, pair


def ejecutar(
    propuesta,
    seleccionados,
    salida,
    tareas,
    fps,
    equipo,
    progreso,
    control,
    crear_previsualizacion=True,
    previsualizacion_en_vivo=False,
):
    """Inicia la coordinación recuperable de escritorio con las referencias elegidas.

    Delega el guardado y la ejecución por bloques en estabilizacion. La
    cadencia y las opciones de vista no cambian las medidas calculadas.
    """
    from .estabilizacion import iniciar_trabajo

    return iniciar_trabajo(
        propuesta,
        seleccionados,
        salida,
        tareas,
        fps,
        equipo,
        progreso,
        control,
        crear_previsualizacion,
        previsualizacion_en_vivo,
    )


def abrir_trabajo(ruta):
    """Abre el estado de un trabajo existente sin iniciar otra estimación."""
    from .estabilizacion import abrir_estado

    return abrir_estado(ruta)
