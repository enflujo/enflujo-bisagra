"""Ensayo reproducible sobre un tramo, con entrega nativa optativa y aislada.

Ejemplo: .venv/Scripts/python.exe -m experimentos.comparar_rotacion --generar
"""

import argparse
import copy
import inspect
import json
import shutil
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from pathlib import Path

import cv2
import numpy as np

from bisagra.entrada_salida import (
    guardar_json_atomico,
    huella_archivo,
    huella_datos,
    inventario_fuente,
)
from bisagra.proceso import cargar_calibracion, registros
from bisagra.segmentacion import segmentar_registros
from bisagra_escritorio.motor import Video, leer_verificado, par_comparativo
from bisagra_escritorio.previsualizacion import guardar_par
from bisagra_escritorio.proyecto import guardar as guardar_proyecto
from bisagra_escritorio.puente_resolve import parametros_fusion

from . import rotacion_densa as denso


def mediciones(base, inicio, cantidad, carpeta, config):
    spec = json.loads((base / "analysis/run.json").read_text(encoding="utf-8"))
    archivos = inventario_fuente(spec)
    cal, perfil, ref, _ = cargar_calibracion(base / "calibration")
    filas = {r["ordinal"]: r for r in registros(base / "analysis")}
    indices = list(range(inicio, inicio + cantidad))
    if any(i not in filas for i in indices):
        raise ValueError("El tramo debe tener medidas guardadas para cada cuadro.")
    if len(cal["anchors"]) != 2 or any(
        a.get("clipped_side") not in ("left", "right", "top", "bottom") for a in cal["anchors"]
    ):
        raise ValueError(
            "Este ensayo de identidad requiere dos perforaciones parciales calibradas."
        )
    firma = huella_datos(
        {
            "source": str(base),
            "files": [archivos[i] for i in indices],
            "calibration": huella_archivo(base / "calibration/calibration.json"),
            "functions": [
                inspect.getsource(f)
                for f in [
                    denso.mascara_borde,
                    denso.informacion_angular,
                    denso.ventana_con_mascara,
                    denso.medir_orientacion,
                ]
            ],
            "config": asdict(config),
        }
    )
    ruta = carpeta / "mediciones.json"
    imagenes = carpeta / "imagenes.npz"
    if ruta.exists() and imagenes.exists():
        cache = json.loads(ruta.read_text(encoding="utf-8"))
        if cache["signature"] == firma and cache["images_sha256"] == huella_archivo(imagenes):
            with np.load(imagenes) as datos:
                frames = {i: datos[f"f{i:05}"].copy() for i in indices}
            print("Observaciones experimentales verificadas y reutilizadas.", flush=True)
            return spec, cal, perfil, ref, filas, frames, cache

    def leer(i):
        g, meta = leer_verificado(spec["source_root"], archivos[i], perfil["settings"]["max_width"])
        if meta["original_shape"] != filas[i]["metadata"]["original_shape"] or g.shape != ref.shape:
            raise ValueError("Cambió la geometría de un original.")
        return i, g

    with ThreadPoolExecutor(max_workers=4) as pool:
        frames = dict(pool.map(leer, indices))
    np.savez_compressed(imagenes, **{f"f{i:05}": g for i, g in frames.items()})
    absolutas = []
    pares = []
    for n, i in enumerate(indices):
        actual = frames[i]
        fila = filas[i]
        for indice, (a, o) in enumerate(zip(cal["anchors"], fila["anchors"])):
            medida = denso.medir_orientacion(
                ref, actual, a, denso.desplazamiento_observado(o), config
            )
            absolutas.append({"frame": i, "anchor": indice, **medida})
        if n:
            anterior = indices[n - 1]
            hipotesis = []
            for desde, hasta in [(0, 1), (1, 0)]:
                delta_previo = denso.desplazamiento_observado(filas[anterior]["anchors"][desde])
                delta_actual = denso.desplazamiento_observado(fila["anchors"][hasta])
                if delta_previo is None or delta_actual is None:
                    hipotesis.append(
                        {
                            "valid": False,
                            "from_anchor": desde,
                            "to_anchor": hasta,
                            "reason": "missing_seed",
                        }
                    )
                    continue
                a = denso.trasladar_ancla(cal["anchors"][desde], delta_previo)
                origen = np.array(cal["anchors"][hasta]["visible_hole_box"][:2]) + delta_actual
                medida = denso.medir_orientacion(
                    frames[anterior],
                    actual,
                    a,
                    origen - np.array(a["visible_hole_box"][:2]),
                    config,
                )
                hipotesis.append({"from_anchor": desde, "to_anchor": hasta, **medida})
            pares.append({"previous": anterior, "frame": i, "hypotheses": hipotesis})
        print(f"Medición física densa {n + 1}/{cantidad}: {i:05}.dng", flush=True)
    cache = {
        "signature": firma,
        "images_sha256": huella_archivo(imagenes),
        "absolute": absolutas,
        "pairs": pares,
    }
    guardar_json_atomico(ruta, cache)
    return spec, cal, perfil, ref, filas, frames, cache


def resolver(indices, cache, filas, cal, config):
    direccion = denso.seleccionar_direccion(cache["pairs"], config)
    relativas = []
    if direccion["valid"]:
        for par in cache["pairs"]:
            q = next(
                h
                for h in par["hypotheses"]
                if h["from_anchor"] == direccion["from_anchor"]
                and h["to_anchor"] == direccion["to_anchor"]
            )
            if (
                q.get("valid")
                and q["score"] >= config.enlace_puntuacion_minima
                and q["roundtrip_px"] <= config.enlace_ida_vuelta_max_px
            ):
                relativas.append({"previous": par["previous"], "frame": par["frame"], **q})
    angulos = denso.fusionar_angulos(indices, cache["absolute"], relativas, config)
    nuevas = []
    for i in indices:
        original = filas[i]
        fila = copy.deepcopy(original)
        solucion = angulos[i]
        pose = (
            denso.pose_con_giro(original, solucion["angle_deg"], cal["reference_meta"])
            if solucion["valid"]
            else None
        )
        motivo_respaldo = None
        if pose is not None:
            H, W = original["metadata"]["analysis_shape"]
            centro = np.array([(W - 1) / 2, (H - 1) / 2, 1.0])
            movimiento = (np.asarray(pose["matrix"]) @ centro - centro)[:2]
            limite = cal["profile"]["settings"]["max_translation_fraction"] * np.hypot(H, W)
            if not np.isfinite(movimiento).all() or np.linalg.norm(movimiento) > limite:
                pose = None
                motivo_respaldo = "capture_motion_limits"
        if pose is not None:
            for k in (
                "physical_geometry",
                "rotation_evidence",
                "inlier_anchors",
                "residual_analysis_px",
                "local_geometry_failure",
            ):
                fila.pop(k, None)
            fila.update(pose, status="accepted", reason="physical_consensus", model="rigid")
            fila["rotation_evidence"] = {
                "angle_deg": solucion["angle_deg"],
                "method": "dense_physical_pose_graph",
            }
            parametros_fusion(
                fila["matrix_source_to_reference_original"], cal["reference_meta"]["original_shape"]
            )
        fila["experimental_pose"] = {
            **solucion,
            "baseline_fallback": pose is None,
            "absolute_measurements": sum(
                q["frame"] == i and q.get("valid", False) for q in cache["absolute"]
            ),
        }
        if motivo_respaldo:
            fila["experimental_pose"]["fallback_reason"] = motivo_respaldo
        nuevas.append(fila)
    return nuevas, direccion, relativas


def publicar(
    base, spec, cal, perfil, frames, nuevas, carpeta, inicio, config, cache, direccion, relativas
):
    destino = base.parent / f"castle_rotacion_experimental_{inicio}_{nuevas[-1]['ordinal']}"
    if destino.exists():
        raise FileExistsError("El ensayo nativo ya existe: " + str(destino))
    destino.mkdir()
    shutil.copytree(base / "calibration", destino / "calibration")
    run = destino / "analysis"
    run.mkdir()
    nuevo = copy.deepcopy(spec)
    nuevo["selection"] = {"start": inicio, "count": len(nuevas), "step": 1}
    firma = huella_archivo(Path(denso.__file__))
    firma_corredor = huella_archivo(Path(__file__))
    nuevo["estimation_signature"] = huella_datos(
        {"experimental_dense_rotation": firma, "runner": firma_corredor, "config": asdict(config)}
    )
    nuevo["engine_code_digest"] = huella_datos({"module": firma, "runner": firma_corredor})
    nuevo["experimental_estimator"] = {
        "name": "dense_physical_rotation",
        "module_sha256": firma,
        "runner_sha256": firma_corredor,
        "baseline_job": str(base),
        "baseline_run_hash": spec["run_hash"],
        "observation_signature": cache["signature"],
        "config": asdict(config),
        "transport_direction": direccion,
        "accepted_temporal_links": len(relativas),
    }
    nuevo["execution"] = {
        **nuevo["execution"],
        "preview_enabled": True,
        "live_preview_enabled": True,
        "experimental_reference_file": cal["reference_file"],
        "order": "joint physical angle graph on frozen segment; measured temporal increments",
    }
    nuevo.pop("run_hash", None)
    nuevo["run_hash"] = huella_datos(nuevo)
    guardar_json_atomico(run / "run.json", nuevo)
    for n in range(0, len(nuevas), 32):
        guardar_json_atomico(run / f"batch_{n // 32:06d}.json", nuevas[n : n + 32])
    guardar_json_atomico(run / "segments.json", segmentar_registros(nuevas, perfil["settings"]))
    video = Video(
        destino / "comparison.mp4",
        (540, 1440),
        18,
        {"ffmpeg": shutil.which("ffmpeg"), "encoder": "libx264"},
        threading.Event(),
    )
    try:
        for fila in nuevas:
            par = par_comparativo(
                frames[fila["ordinal"]], fila, cal["reference_meta"]["analysis_shape"]
            )
            guardar_par(destino, fila, par)
            video.write(par)
        video.close()
    except BaseException:
        video.close(abort=True)
        raise
    guardar_json_atomico(
        destino / "preview.json",
        {
            "fps": 18,
            "frames": len(nuevas),
            "encoder": "libx264",
            "run_hash": nuevo["run_hash"],
            "review_digest": None,
        },
    )
    guardar_json_atomico(
        run / "progress.json",
        {
            "processed": len(nuevas),
            "selected": len(nuevas),
            "accepted": sum(f["status"] == "accepted" for f in nuevas),
            "state": "complete",
            "complete": True,
            "preview_state": "ready",
            "preview_enabled": True,
        },
    )
    proyecto = (
        base.parent.parent.parent
        / "proyectos"
        / f"castle_rotacion_experimental_{inicio}_{nuevas[-1]['ordinal']}.bisagra"
    )
    guardar_proyecto(
        proyecto,
        {
            "source": spec["source_root"],
            "format": perfil["film_format"],
            "start": inicio,
            "count": len(nuevas),
            "whole": False,
            "reference": spec["execution"]["reference_index"],
            "workers": 4,
            "playback_fps": 18,
            "video_preview": True,
            "output": str(base.parent),
        },
        str(destino),
    )
    return {"job": str(destino), "project": str(proyecto)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--inicio", type=int, default=470)
    parser.add_argument("--cantidad", type=int, default=21)
    parser.add_argument("--generar", action="store_true")
    args = parser.parse_args()
    if args.inicio < 0 or args.cantidad < 4:
        raise ValueError("Se requiere un tramo de al menos cuatro cuadros.")
    cv2.setNumThreads(1)
    raiz = Path(__file__).resolve().parents[1]
    base = raiz / "results/desktop/castle_geometria_fisica_20261130_final"
    carpeta = (
        raiz
        / f"results/estudio_rotacion_sin_overscan/tramo_{args.inicio}_{args.inicio + args.cantidad - 1}"
    )
    carpeta.mkdir(parents=True, exist_ok=True)
    protegidos = [
        base / "analysis/run.json",
        base / "calibration/calibration.json",
        base / "comparison.mp4",
        *sorted((base / "analysis").glob("batch_*.json")),
    ]
    antes = {str(p): huella_archivo(p) for p in protegidos}
    config = denso.Configuracion()
    inicio = time.perf_counter()
    spec, cal, perfil, ref, filas, frames, cache = mediciones(
        base, args.inicio, args.cantidad, carpeta, config
    )
    indices = sorted(frames)
    nuevas, direccion, relativas = resolver(indices, cache, filas, cal, config)
    guardar_json_atomico(carpeta / "poses.json", nuevas)
    resumen = {
        "frames": len(nuevas),
        "seconds": time.perf_counter() - inicio,
        "direction": direccion,
        "valid_absolute_observations": sum(m.get("valid", False) for m in cache["absolute"]),
        "valid_relative_links": len(relativas),
        "baseline_fallbacks": [
            r["ordinal"] for r in nuevas if r["experimental_pose"]["baseline_fallback"]
        ],
        "angles": [
            {
                "frame": r["ordinal"],
                "baseline": float(
                    np.degrees(
                        np.arctan2(
                            filas[r["ordinal"]]["matrix_source_to_reference_original"][1][0],
                            filas[r["ordinal"]]["matrix_source_to_reference_original"][0][0],
                        )
                    )
                ),
                "candidate": r["experimental_pose"].get("angle_deg"),
            }
            for r in nuevas
        ],
    }
    if args.generar:
        resumen.update(
            publicar(
                base,
                spec,
                cal,
                perfil,
                frames,
                nuevas,
                carpeta,
                args.inicio,
                config,
                cache,
                direccion,
                relativas,
            )
        )
    despues = {str(p): huella_archivo(p) for p in protegidos}
    if antes != despues:
        raise RuntimeError("Cambió un artefacto de referencia durante el ensayo.")
    resumen["baseline_artifacts_unchanged"] = True
    guardar_json_atomico(carpeta / "resumen.json", resumen)
    print(json.dumps(resumen), flush=True)


if __name__ == "__main__":
    main()
