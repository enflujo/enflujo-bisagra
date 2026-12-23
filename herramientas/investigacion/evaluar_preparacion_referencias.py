"""Control numérico y evaluación asistida sobre desarrollo congelado.

python -B -m herramientas.investigacion.evaluar_preparacion_referencias --modo control
python -B -m herramientas.investigacion.evaluar_preparacion_referencias --modo asistida

Las zonas declaradas son datos de calibración, no excepciones del estimador.
La reserva no se lee ni se ejecuta. No se optimizan parámetros con resultados.
"""

import argparse
import json
import shutil
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np

from bisagra.concurrencia import mapear_acotado
from bisagra.detectores import preparar_referencia
from bisagra.entrada_salida import guardar_json_atomico, huella_datos
from bisagra.proceso import calibrar, cargar_calibracion
from bisagra_escritorio import motor

from .validar_corpus import RAIZ, entorno, listar, memoria, resumir, verificar

BASE = RAIZ / "results/corpus_estabilizacion_v1"
SALIDA = BASE / "preparacion_referencias_v1"


def ejecutar(modo):
    corpus = json.loads((BASE / "corpus.json").read_text(encoding="utf-8"))
    copia = dict(corpus)
    firma = copia.pop("corpus_digest")
    assert huella_datos(copia) == firma
    zonas = json.loads((SALIDA / "zonas_fisicas.json").read_text(encoding="utf-8"))
    copia = dict(zonas)
    firma = copia.pop("configuration_digest")
    assert huella_datos(copia) == firma
    assert zonas["corpus_digest"] == corpus["corpus_digest"]
    regiones = {c["id"]: c["physical_zones"] for c in zonas["captures"]}
    if modo == "asistida":
        control = json.loads((SALIDA / "control/resumen.json").read_text(encoding="utf-8"))
        if control["corpus_digest"] != corpus["corpus_digest"] or any(
            c["state"] == "source_unavailable" for c in control["captures"]
        ):
            raise ValueError(
                "Completa primero el control y su verificación SHA-256 de las nueve fuentes."
            )
    salida = SALIDA / modo
    if (salida / "resumen.json").exists():
        anterior = json.loads((salida / "resumen.json").read_text(encoding="utf-8"))
        recuperables = [
            c
            for c in anterior["captures"]
            if c["state"] == "source_unavailable" and Path(c["source"]).is_dir()
        ]
        if not recuperables:
            raise FileExistsError("La evaluación ya terminó; no se sobrescribe.")
        shutil.copy2(salida / "resumen.json", salida / "resumen_antes_restauracion.json")
    salida.mkdir(exist_ok=True)
    guardar_json_atomico(salida / "entorno.json", entorno())
    cv2.setNumThreads(1)
    cancelacion = threading.Event()
    resultados = []
    inicio = time.perf_counter()
    for c in corpus["captures"]:
        if c["split"] != "development":
            continue
        destino = salida / c["id"]
        destino.mkdir(exist_ok=True)
        if (destino / "resumen.json").exists():
            previo = json.loads((destino / "resumen.json").read_text(encoding="utf-8"))
            if previo["state"] == "source_unavailable" and Path(c["folder"]).is_dir():
                shutil.copy2(
                    destino / "resumen.json", destino / "incidencia_fuente_restaurada.json"
                )
            else:
                resultados.append(previo)
                continue
        if not Path(c["folder"]).is_dir():
            r = {
                "id": c["id"],
                "state": "source_unavailable",
                "selected": 96,
                "accepted": 0,
                "review": 0,
                "unmeasured": 96,
                "source": c["folder"],
                "reason": "La carpeta congelada ya no está disponible; no se sustituye por otra bobina.",
            }
            guardar_json_atomico(destino / "resumen.json", r)
            resultados.append(r)
            print("FUENTE NO DISPONIBLE " + c["id"], flush=True)
            continue
        archivos = listar(c["folder"])
        if huella_datos(archivos) != c["source_inventory_digest"]:
            raise ValueError("Cambió la fuente " + c["id"])
        for f in {f["ordinal"]: f for f in c["frames"] + c["calibration_frames"]}.values():
            # Una verificación completa por fase, compartida con el control.
            # El lector del motor verifica tamaño/fecha antes y después de
            # cada decodificación; evitar otra pasada de GB de hashing.
            verificar(c["folder"], f, checksum=modo == "control")
        t = time.perf_counter()
        propuesta = None
        if modo == "control":
            calpath = BASE / "linea_base" / c["id"] / "calibration"
            if not calpath.exists():
                r = {
                    "id": c["id"],
                    "state": "baseline_calibration_failed",
                    "selected": 96,
                    "accepted": 0,
                    "review": 0,
                    "unmeasured": 96,
                    "matrix_max_difference": 0.0,
                }
                guardar_json_atomico(destino / "resumen.json", r)
                resultados.append(r)
                continue
            referencia_elegida = c["reference_ordinal"]
        else:
            try:
                propuesta = motor.detectar(
                    c["folder"],
                    0,
                    None,
                    c["film_format"],
                    2,
                    lambda p, t: print(f"PREPARANDO {c['id']}: {p}%", flush=True),
                    cancelacion,
                    indice_referencia=c["reference_ordinal"],
                    zonas_fisicas=regiones[c["id"]],
                    comparar_vecinos=True,
                )
            except (ValueError, RuntimeError, OSError, cv2.error) as error:
                r = {
                    "id": c["id"],
                    "state": "preparation_failed",
                    "selected": 96,
                    "accepted": 0,
                    "review": 0,
                    "unmeasured": 96,
                    "error": str(error),
                    "preparation_seconds": time.perf_counter() - t,
                }
                guardar_json_atomico(destino / "resumen.json", r)
                resultados.append(r)
                print("SIN PREPARACION " + c["id"], flush=True)
                continue
            referencia_elegida = propuesta["reference_index"]
            calpath = destino / "calibration"
            perfil = {
                "film_format": c["film_format"],
                "anchors": [p["anchor"] for p in propuesta["proposals"]],
                "settings": {"model": "physical-auto"},
                "preparacion_imagen": None,
                "preparacion_referencias": propuesta["reference_selection"],
            }
            calibrar(Path(c["folder"]) / archivos[referencia_elegida]["name"], perfil, calpath)
            guardar_json_atomico(destino / "preparacion.json", propuesta["reference_selection"])
        cal, perfil, referencia, plantillas = cargar_calibracion(calpath)
        cal = {
            **cal,
            "_prepared_anchors": [
                preparar_referencia(t, a) for a, t in zip(cal["anchors"], plantillas)
            ],
        }
        segundos_preparacion = time.perf_counter() - t
        filas = []
        maxd = 0.0
        max_pixel = 0.0
        ventanas = []
        for j, v in enumerate(c["windows"], 1):
            t = time.perf_counter()
            trabajos = [
                (
                    c["folder"],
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
            with ThreadPoolExecutor(max_workers=2) as pool:
                parte = [r for r, _ in mapear_acotado(pool, motor.analizar_fotograma, trabajos, 4)]
            duracion = time.perf_counter() - t
            guardar_json_atomico(destino / f"ventana_{j}.json", parte)
            if modo == "control":
                previo = json.loads(
                    (BASE / "linea_base" / c["id"] / f"ventana_{j}.json").read_text(
                        encoding="utf-8"
                    )
                )
                for a, b in zip(parte, previo):
                    if a["ordinal"] != b["ordinal"] or a["status"] != b["status"]:
                        raise ValueError("El control cambió estado o identidad: " + c["id"])
                    if a["status"] == "accepted":
                        diferencia = float(
                            np.max(
                                np.abs(
                                    np.array(a["matrix_source_to_reference_original"])
                                    - b["matrix_source_to_reference_original"]
                                )
                            )
                        )
                        maxd = max(maxd, diferencia)
                        H, W = a["metadata"]["original_shape"]
                        esquinas = np.array(
                            [[0, 0, 1], [W - 1, 0, 1], [0, H - 1, 1], [W - 1, H - 1, 1]]
                        )
                        delta = (
                            esquinas
                            @ (
                                np.array(a["matrix_source_to_reference_original"])
                                - b["matrix_source_to_reference_original"]
                            ).T
                        )
                        error_pixel = float(np.max(np.linalg.norm(delta[:, :2], axis=1)))
                        max_pixel = max(max_pixel, error_pixel)
                        # Comprobar píxeles originales, no igualdad binaria de
                        # SVD/ECC en tareas nativas. 1e-4 px está muy por debajo
                        # del mínimo de anotación (2 px); no es una tolerancia del motor.
                        if error_pixel > 1e-4:
                            raise ValueError("El control numérico cambió: " + c["id"])
            ventanas.append({"window": j, **v, **resumir(parte), "wall_seconds": duracion})
            filas.extend(parte)
            print(
                f"{modo} {c['id']} V{j}: {sum(f['status'] == 'accepted' for f in parte)}/32",
                flush=True,
            )
        r = {
            "id": c["id"],
            "state": "measured",
            "selected": 96,
            **resumir(filas),
            "unmeasured": 0,
            "reference_requested": c["reference_ordinal"],
            "reference_selected": referencia_elegida,
            "anchors": len(cal["anchors"]),
            "preparation_seconds": segundos_preparacion,
            "windows": ventanas,
            "matrix_max_difference": maxd if modo == "control" else None,
            "corner_difference_original_px": max_pixel if modo == "control" else None,
            **memoria(),
        }
        guardar_json_atomico(destino / "resumen.json", r)
        resultados.append(r)
    resumen = {
        "mode": modo,
        "corpus_digest": corpus["corpus_digest"],
        "configuration_digest": zonas["configuration_digest"],
        "selected": 864,
        "reserve_not_evaluated": 288,
        "captures": resultados,
        "accepted": sum(r["accepted"] for r in resultados),
        "review": sum(r["review"] for r in resultados),
        "unmeasured": sum(r["unmeasured"] for r in resultados),
        "wall_seconds": time.perf_counter() - inicio,
        **memoria(),
        "source_verification": "SHA-256 en el control; inventario y tamaño/fecha verificados en ambas pasadas; lector verificado antes/después.",
        "interpretation": "Preparación asistida y referencia local; aceptación no certifica precisión. No comparar matrices de referencias distintas sin cambiar su base.",
    }
    assert resumen["accepted"] + resumen["review"] + resumen["unmeasured"] == 864
    guardar_json_atomico(salida / "resumen.json", resumen)
    print(
        json.dumps({k: v for k, v in resumen.items() if k != "captures"}, ensure_ascii=False),
        flush=True,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--modo", choices=("control", "asistida"), required=True)
    ejecutar(parser.parse_args().modo)
