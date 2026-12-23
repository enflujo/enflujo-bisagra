"""Corpus acotado y línea de base del motor vigente, sin ajustes por material.

python -m herramientas.investigacion.validar_corpus --fase preparar
python -m herramientas.investigacion.validar_corpus --fase medir

Preparar congela nombres, índices y SHA-256 de las ventanas y las muestras de
calibración. Medir ejecuta solamente desarrollo; la reserva queda sin medir.
No transforma originales ni modifica el motor. No mide error verdadero sin
anotaciones independientes: aceptación y residuo interno son diagnósticos.
"""

import argparse
import importlib.metadata
import json
import os
import platform
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from bisagra.concurrencia import mapear_acotado
from bisagra.detectores import preparar_referencia
from bisagra.entrada_salida import (
    SUPPORTED,
    clave_natural,
    guardar_json_atomico,
    huella_archivo,
    huella_datos,
    leer_analisis,
)
from bisagra.proceso import calibrar, cargar_calibracion
from bisagra_escritorio import motor
from bisagra_escritorio.estabilizacion import firma_estimacion

RAIZ = Path(__file__).resolve().parents[2]
INVENTARIO = RAIZ / "results/inventario_materiales_20261202"


def entorno():
    return {
        "python": platform.python_version(),
        "platform": platform.platform(),
        "cpu_logical": os.cpu_count(),
        "packages": {
            nombre: importlib.metadata.version(nombre)
            for nombre in ("numpy", "opencv-python-headless", "rawpy", "tifffile", "pillow")
        },
        "opencv_build": cv2.getBuildInformation(),
        "engine_signature": firma_estimacion(),
        "code_sha256": {
            str(p.relative_to(RAIZ)): huella_archivo(p)
            for carpeta in ("bisagra", "bisagra_escritorio")
            for p in sorted((RAIZ / carpeta).glob("*.py"))
        },
        "runner_sha256": huella_archivo(__file__),
    }


def memoria():
    if os.name != "nt":
        return {}
    import ctypes
    from ctypes import wintypes

    class Contadores(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD)] + [
            (nombre, ctypes.c_size_t)
            for nombre in (
                "PeakWorkingSetSize",
                "WorkingSetSize",
                "QuotaPeakPagedPoolUsage",
                "QuotaPagedPoolUsage",
                "QuotaPeakNonPagedPoolUsage",
                "QuotaNonPagedPoolUsage",
                "PagefileUsage",
                "PeakPagefileUsage",
            )
        ]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    psapi = ctypes.WinDLL("psapi", use_last_error=True)
    psapi.GetProcessMemoryInfo.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(Contadores),
        wintypes.DWORD,
    ]
    datos = Contadores()
    datos.cb = ctypes.sizeof(datos)
    if not psapi.GetProcessMemoryInfo(kernel.GetCurrentProcess(), ctypes.byref(datos), datos.cb):
        raise ctypes.WinError(ctypes.get_last_error())
    return {
        "working_set_bytes": datos.WorkingSetSize,
        "peak_working_set_process_bytes": datos.PeakWorkingSetSize,
    }


def listar(carpeta):
    archivos = []
    with os.scandir(carpeta) as entradas:
        for entrada in entradas:
            path = Path(entrada.path)
            if path.suffix.lower() in SUPPORTED and entrada.is_file(follow_symlinks=False):
                stat = entrada.stat(follow_symlinks=False)
                archivos.append(
                    (
                        path,
                        {"name": entrada.name, "size": stat.st_size, "mtime_ns": stat.st_mtime_ns},
                    )
                )
    archivos.sort(key=lambda par: clave_natural(par[0]))
    return [entrada for _, entrada in archivos]


def verificar(carpeta, muestra, checksum=False):
    path = Path(carpeta) / muestra["source"]["name"]
    stat = path.stat()
    if (stat.st_size, stat.st_mtime_ns) != (
        muestra["source"]["size"],
        muestra["source"]["mtime_ns"],
    ):
        raise ValueError("Cambió un original del corpus: " + str(path))
    if checksum and huella_archivo(path) != muestra["sha256"]:
        raise ValueError("Cambió el SHA-256 del original: " + str(path))
    return path


def vista(gris):
    lo, hi = np.percentile(gris, [0.5, 99.8])
    return Image.fromarray(
        np.uint8(np.clip((gris - lo) / max(float(hi - lo), 0.001), 0, 1) ** 0.5 * 255)
    ).convert("RGB")


def fuente():
    try:
        return ImageFont.truetype("C:/Windows/Fonts/arial.ttf", 18)
    except OSError:
        return ImageFont.load_default()


def formato(carpeta):
    partes = str(carpeta).lower()
    if "9.5mm" in partes or "pathe" in partes:
        return "9.5mm"
    if "super8" in partes:
        return "super8"
    if "16mm" in partes:
        return "16mm"
    if "8mm" in partes or "doble8" in partes:
        return "8mm"
    return "custom"


def preparar(salida):
    if (salida / "corpus.json").exists():
        raise FileExistsError("El corpus ya está congelado. Usa --fase medir; no se sobrescribe.")
    inventario = json.loads((INVENTARIO / "inventario.json").read_text(encoding="utf-8"))
    revision = json.loads((INVENTARIO / "revision_visual.json").read_text(encoding="utf-8"))
    por_id = {s["id"]: s for s in inventario["sequences"]}
    elegidas = [r for r in revision["captures"] if r["corpus"] != "no_seleccionado"]
    if len(elegidas) != 12:
        raise ValueError("Se esperaban exactamente las 12 capturas propuestas.")
    for r in elegidas:
        root = Path(r["folder"]).resolve()
        if salida == root or salida.is_relative_to(root):
            raise ValueError("Los artefactos deben quedar fuera de los originales.")
    salida.mkdir(parents=True, exist_ok=True)
    (salida / "laminas").mkdir(exist_ok=True)
    (salida / "preparacion").mkdir(exist_ok=True)
    guardar_json_atomico(salida / "entorno_preparacion.json", entorno())
    capturas = []
    for r in elegidas:
        previo = por_id[r["id"]]
        if r["folder"] != previo["folder"] or r["pattern"] != previo["pattern"]:
            raise ValueError("La selección no corresponde al inventario.")
        archivos = listar(r["folder"])
        if len(archivos) != r["frames"]:
            raise ValueError("Cambió la cantidad de originales: " + r["folder"])
        referencia = next(
            (m for m in previo["samples"] if m.get("filename_number") == 100),
            previo["samples"][len(previo["samples"]) // 2],
        )
        ref_indice = referencia["ordinal_zero_based"]
        if archivos[ref_indice]["name"] != Path(referencia["path"]).name:
            raise ValueError("Cambió la identidad del fotograma de referencia.")
        ventanas = r["ventanas_propuestas_ordinal_base_cero"]
        seleccion = {i for v in ventanas for i in range(v["start"], v["start"] + v["count"])}
        indices_calibracion = motor.indices_muestra(0, len(archivos), ref_indice)
        todos = sorted(seleccion | set(indices_calibracion) | {ref_indice})
        muestras = {}
        for indice in todos:
            entrada = archivos[indice]
            p = Path(r["folder"]) / entrada["name"]
            muestra = {"ordinal": indice, "source": entrada, "sha256": huella_archivo(p)}
            verificar(r["folder"], muestra)
            muestras[indice] = muestra
        hoja = Image.new("RGB", (1500, 1125), "#202020")
        dibujo = ImageDraw.Draw(hoja)
        for j, v in enumerate(ventanas):
            for k, indice in enumerate(
                [v["start"], v["start"] + v["count"] // 2, v["start"] + v["count"] - 1]
            ):
                muestra = muestras[indice]
                path = verificar(r["folder"], muestra)
                try:
                    gris, meta = leer_analisis(path)
                    verificar(r["folder"], muestra)
                    muestra["metadata"] = meta
                    im = vista(gris)
                    im.thumbnail((490, 330))
                    hoja.paste(
                        im, (k * 500 + (500 - im.width) // 2, j * 375 + 40 + (330 - im.height) // 2)
                    )
                    muestra["decoded"] = True
                except (ValueError, RuntimeError, OSError, cv2.error) as error:
                    muestra.update(decoded=False, decode_error=str(error))
                dibujo.text(
                    (k * 500 + 6, j * 375 + 5),
                    f"{r['id']} V{j + 1} | ordinal {indice} | {path.name}",
                    fill="white",
                    font=fuente(),
                )
        hoja.save(salida / "laminas" / f"{r['id']}.jpg", quality=93)
        captura = {
            "id": r["id"],
            "folder": r["folder"],
            "film_format": formato(r["folder"]),
            "split": "reserve" if r["corpus"] == "reserva_provisional" else "development",
            "count_full_capture": len(archivos),
            "source_inventory_digest": huella_datos(archivos),
            "reference_ordinal": ref_indice,
            "calibration_sample_ordinals": indices_calibracion,
            "windows": ventanas,
            "frames": [muestras[i] for i in sorted(seleccion)],
            "calibration_frames": [muestras[i] for i in indices_calibracion],
            "inventory_visual_classification": r["perforaciones"],
            "reason": r["motivo_seleccion"],
            "contact_sheet": f"laminas/{r['id']}.jpg",
        }
        guardar_json_atomico(salida / "preparacion" / f"{r['id']}.json", captura)
        capturas.append(captura)
        print(f"PREPARADA {r['id']}: 96 cuadros + calibración, {captura['split']}", flush=True)
    manifest = {
        "schema": 1,
        "name": "corpus_estabilizacion_v1",
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "assumptions_confirmed_by_user": {
            "each_folder_is_a_different_reel": True,
            "same_scanner_camera": True,
        },
        "scope": "Cámara común; diversidad de bobinas, contraste, daño y soporte visible. No evaluación entre cámaras.",
        "protocol": {
            "reference": "Archivo 100 o posición ordinal próxima según inventario.",
            "calibration": "Detección automática actual en muestras locales de hasta 48 cuadros alrededor de referencia.",
            "model": "physical-auto",
            "image_preparation": None,
            "opencv_threads": 1,
            "workers": 2,
            "manual_roi_retries": 0,
            "threshold_tuning": False,
            "preview_during_measurement": False,
            "reserve_policy": "Verificar fuentes y encuadres; no ejecutar estimador ni usar sus fallos para desarrollo.",
            "failure_policy": "Conservar fallos de calibración y cuadros rechazados en el denominador; no sustituir bobinas.",
            "quality_policy": "Aceptación, calidad y residuo son internos; no equivalen a error real ni precisión certificada.",
        },
        "captures": capturas,
    }
    manifest["corpus_digest"] = huella_datos(manifest)
    guardar_json_atomico(salida / "corpus.json", manifest)
    print("CORPUS CONGELADO " + manifest["corpus_digest"], flush=True)


def resumir(filas):
    aceptadas = [f for f in filas if f.get("status") == "accepted"]
    tiempos = {
        nombre: sum(f.get("timings", {}).get(nombre, 0) for f in filas)
        for nombre in ("read", "registration", "diagnostic", "preview")
    }
    residuos = [f["residual_analysis_px"] for f in aceptadas if "residual_analysis_px" in f]
    return {
        "measured": len(filas),
        "accepted": len(aceptadas),
        "review": len(filas) - len(aceptadas),
        "reasons": dict(
            Counter(f.get("reason", "unknown") for f in filas if f.get("status") != "accepted")
        ),
        "models": dict(Counter(f.get("model", "unknown") for f in aceptadas)),
        "thread_stage_seconds": tiempos,
        "internal_residual_analysis_px_p50_p95": np.percentile(residuos, [50, 95]).tolist()
        if residuos
        else None,
    }


def medir(salida):
    corpus = json.loads((salida / "corpus.json").read_text(encoding="utf-8"))
    copia = dict(corpus)
    esperado = copia.pop("corpus_digest")
    if huella_datos(copia) != esperado:
        raise ValueError("El corpus congelado fue modificado.")
    entorno_medicion = entorno()
    entorno_preparacion = json.loads(
        (salida / "entorno_preparacion.json").read_text(encoding="utf-8")
    )
    if entorno_medicion["engine_signature"] != entorno_preparacion["engine_signature"]:
        raise ValueError("Cambió el motor después de congelar el corpus.")
    salida_run = salida / "linea_base"
    if (salida_run / "resumen.json").exists():
        raise FileExistsError("La línea de base ya terminó; no se sobrescribe.")
    salida_run.mkdir(exist_ok=True)
    guardar_json_atomico(salida_run / "entorno.json", entorno_medicion)
    cv2.setNumThreads(1)
    resultados = []
    cancelacion = threading.Event()
    inicio_total = time.perf_counter()
    for captura in corpus["captures"]:
        if captura["split"] != "development":
            continue
        cdir = salida_run / captura["id"]
        cdir.mkdir(exist_ok=True)
        if (cdir / "resumen.json").exists():
            resultados.append(json.loads((cdir / "resumen.json").read_text(encoding="utf-8")))
            print("RECUPERADA " + captura["id"], flush=True)
            continue
        inicio = time.perf_counter()
        archivos = listar(captura["folder"])
        if huella_datos(archivos) != captura["source_inventory_digest"]:
            raise ValueError("Cambió el inventario de " + captura["id"])
        for m in {
            m["ordinal"]: m for m in captura["frames"] + captura["calibration_frames"]
        }.values():
            verificar(captura["folder"], m, checksum=True)
        verificacion_segundos = time.perf_counter() - inicio
        inicio_cal = time.perf_counter()
        try:
            propuesta = motor.detectar(
                captura["folder"],
                0,
                None,
                captura["film_format"],
                2,
                lambda p, t: print(f"CALIBRANDO {captura['id']}: {p}%", flush=True),
                cancelacion,
                indice_referencia=captura["reference_ordinal"],
            )
            if huella_datos(propuesta["files"]) != captura["source_inventory_digest"]:
                raise ValueError("Cambió el inventario durante la calibración.")
        except (ValueError, RuntimeError, OSError, cv2.error) as error:
            resultado = {
                "id": captura["id"],
                "state": "automatic_calibration_failed",
                "selected": 96,
                "measured": 0,
                "accepted": 0,
                "review": 0,
                "unmeasured": 96,
                "error": str(error),
                "source_verification_seconds": verificacion_segundos,
                "calibration_seconds": time.perf_counter() - inicio_cal,
                "total_seconds": time.perf_counter() - inicio,
                **memoria(),
            }
            guardar_json_atomico(cdir / "resumen.json", resultado)
            resultados.append(resultado)
            print("CALIBRACION FALLIDA " + captura["id"] + ": " + str(error), flush=True)
            continue
        perfil = {
            "film_format": captura["film_format"],
            "anchors": [p["anchor"] for p in propuesta["proposals"]],
            "settings": {"model": "physical-auto"},
            "preparacion_imagen": None,
        }
        if not (cdir / "calibration").exists():
            calibrar(
                Path(captura["folder"]) / archivos[captura["reference_ordinal"]]["name"],
                perfil,
                cdir / "calibration",
            )
        cal, perfil, referencia, plantillas = cargar_calibracion(cdir / "calibration")
        cal = {
            **cal,
            "_prepared_anchors": [
                preparar_referencia(t, a) for a, t in zip(cal["anchors"], plantillas)
            ],
        }
        calibracion_segundos = time.perf_counter() - inicio_cal
        guardar_json_atomico(
            cdir / "deteccion.json",
            {
                "reference_ordinal": captura["reference_ordinal"],
                "sample_indices": propuesta["sample_indices"],
                "proposals": propuesta["proposals"],
            },
        )
        filas = []
        ventanas = []
        for j, v in enumerate(captura["windows"], 1):
            t = time.perf_counter()
            trabajos = [
                (
                    captura["folder"],
                    archivos[i],
                    i,
                    cal,
                    perfil,
                    referencia,
                    plantillas,
                    cancelacion,
                    False,
                )
                for i in range(v["start"], v["start"] + v["count"])
            ]

            def analizar(args):
                try:
                    return motor.analizar_fotograma(args)[0]
                except (ValueError, RuntimeError, OSError, cv2.error) as error:
                    return {
                        "ordinal": args[2],
                        "source": args[1],
                        "status": "review",
                        "reason": "reader_or_estimator_error",
                        "error": str(error),
                        "matrix": None,
                        "matrix_source_to_reference_original": None,
                    }

            with ThreadPoolExecutor(max_workers=2) as grupo:
                parte = list(mapear_acotado(grupo, analizar, trabajos, 4))
            duracion = time.perf_counter() - t
            guardar_json_atomico(cdir / f"ventana_{j}.json", parte)
            ventanas.append(
                {
                    "window": j,
                    **v,
                    **resumir(parte),
                    "wall_seconds": duracion,
                    "frames_per_second": len(parte) / duracion,
                    **memoria(),
                }
            )
            filas.extend(parte)
            print(
                f"MEDIDA {captura['id']} V{j}: {sum(f['status'] == 'accepted' for f in parte)}/32 aceptados, {duracion:.2f}s",
                flush=True,
            )
        for muestra in captura["frames"]:
            verificar(captura["folder"], muestra)
        resultado = {
            "id": captura["id"],
            "state": "measured",
            "selected": 96,
            "unmeasured": 0,
            **resumir(filas),
            "source_verification_seconds": verificacion_segundos,
            "calibration_seconds": calibracion_segundos,
            "windows": ventanas,
            "anchors": len(cal["anchors"]),
            "total_seconds": time.perf_counter() - inicio,
            **memoria(),
        }
        guardar_json_atomico(cdir / "resumen.json", resultado)
        resultados.append(resultado)
        guardar_json_atomico(
            salida_run / "progreso.json",
            {"completed_captures": len(resultados), "target": 9, "results": resultados},
        )
    resumen = {
        "corpus_digest": corpus["corpus_digest"],
        "engine_signature": entorno_medicion["engine_signature"],
        "development_selected": 864,
        "reserve_unmeasured": 288,
        "captures": resultados,
        "accepted": sum(r["accepted"] for r in resultados),
        "measured": sum(r["measured"] for r in resultados),
        "unmeasured_calibration_failure": sum(r["unmeasured"] for r in resultados),
        "review": sum(r["review"] for r in resultados),
        "wall_seconds_this_invocation": time.perf_counter() - inicio_total,
        "accuracy_status": "not_measured_without_independent_annotations",
        "performance_scope": "Dos hilos, sin vista ni entrega; no equivale a rendimiento de equipos económicos.",
        **memoria(),
    }
    guardar_json_atomico(salida_run / "resumen.json", resumen)
    print(json.dumps(resumen, ensure_ascii=False), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fase", choices=("preparar", "medir"), required=True)
    parser.add_argument("--salida", type=Path, default=RAIZ / "results/corpus_estabilizacion_v1")
    args = parser.parse_args()
    salida = args.salida.resolve()
    if not salida.is_relative_to(RAIZ / "results"):
        raise ValueError("Usa una carpeta de resultados dentro del proyecto.")
    if args.fase == "preparar":
        preparar(salida)
    else:
        medir(salida)


if __name__ == "__main__":
    main()
