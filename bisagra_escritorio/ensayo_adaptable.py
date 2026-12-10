"""Ensayo de geometría física sobre cualquier trabajo, sin modificar su análisis.

No presupone formato, orientación, overscan ni número de perforaciones. La
identidad entre huecos es una hipótesis comprobada localmente, nunca el paso
nominal del formato. El contenido cinematográfico no interviene en el ajuste.
"""

import copy
import shutil
import time
from collections import Counter
from dataclasses import asdict, replace
from pathlib import Path

import cv2
import numpy as np

from bisagra.detectores import lados_ancla
from bisagra.entrada_salida import (
    destino_seguro,
    guardar_json_atomico,
    huella_archivo,
    huella_datos,
    inventario_fuente,
)
from bisagra.proceso import cargar_calibracion
from bisagra.segmentacion import segmentar_registros
from bisagra_escritorio.herramientas_video import ejecutable

from . import estabilizacion, motor
from . import rotacion_densa as denso
from .previsualizacion import guardar_par
from .proyecto import guardar as guardar_proyecto
from .puente_resolve import parametros_fusion


def huella_trabajo(base):
    """Registra huellas de los archivos del trabajo para comprobar que el ensayo no lo altere."""
    rutas = [
        *Path(base).joinpath("analysis").glob("*.json"),
        *Path(base).joinpath("calibration").glob("*"),
        Path(base) / "preview.json",
        Path(base) / "comparison.mp4",
    ]
    return {str(p.relative_to(base)): huella_archivo(p) for p in sorted(rutas) if p.is_file()}


def pares_candidatos(anclas):
    """Enumera hipótesis compatibles entre perforaciones sin suponer paso ni lado fijos."""
    pares = []
    for i, a in enumerate(anclas):
        if a.get("kind", "perforation") != "perforation":
            continue
        for j, b in enumerate(anclas):
            if i == j or b.get("kind", "perforation") != "perforation":
                continue
            # Un borde ausente no demuestra una diferencia física. Comparar extensiones
            # visibles en ambas referencias, admitiendo variación de captura y perforado.
            lados = lados_ancla(a) + lados_ancla(b)
            da = np.array(a.get("visible_hole_box", a["box"])[2:], float)
            db = np.array(b.get("visible_hole_box", b["box"])[2:], float)
            dimensiones = [
                k
                for k in (0, 1)
                if not any(s in (("left", "right") if k == 0 else ("top", "bottom")) for s in lados)
            ]
            if dimensiones and any(not 0.6 <= da[k] / max(db[k], 1) <= 1.67 for k in dimensiones):
                continue
            pares.append((i, j))
    return pares


def consenso_absoluto(medidas, tolerancia=0.2):
    """Da un voto a cada región física, independientemente de su cantidad de píxeles."""
    salida = copy.deepcopy(medidas)
    buenas = [m for m in salida if m.get("valid")]
    if len(buenas) < 2:
        return salida
    a = np.array([m["angle_deg"] for m in buenas])
    soporte = np.abs(a[:, None] - a[None, :]) <= tolerancia
    elegida = soporte[np.argmax(soporte.sum(1))]
    if elegida.sum() <= len(buenas) / 2:
        elegida[:] = False
    for m, conservar in zip(buenas, elegida):
        if not conservar:
            m.update(valid=False, reason="physical_orientation_disagreement")
    return salida


def seleccionar_enlaces(pares, config, tamano=64):
    """Selecciona enlaces temporales medidos que satisfacen los límites de calidad."""
    enlaces = []
    diagnosticos = []
    for inicio in range(0, len(pares), tamano):
        bloque = pares[inicio : inicio + tamano]
        direccion = denso.seleccionar_direccion(bloque, config)
        diagnosticos.append({"first": bloque[0]["frame"], "last": bloque[-1]["frame"], **direccion})
        if not direccion["valid"]:
            continue
        for par in bloque:
            q = next(
                (
                    h
                    for h in par["hypotheses"]
                    if (h["from_anchor"], h["to_anchor"])
                    == (direccion["from_anchor"], direccion["to_anchor"])
                ),
                None,
            )
            if (
                q
                and q.get("valid")
                and q["score"] >= config.enlace_puntuacion_minima
                and q["roundtrip_px"] <= config.enlace_ida_vuelta_max_px
            ):
                enlaces.append({"previous": par["previous"], "frame": par["frame"], **q})
    return enlaces, diagnosticos


def resolver(filas, cal, absolutas, enlaces, config):
    """Combina medidas absolutas y enlaces manteniendo las decisiones de restauración."""
    indices = [f["ordinal"] for f in filas]
    angulos = denso.fusionar_angulos(indices, absolutas, enlaces, config)
    salida = []
    for original in filas:
        fila = copy.deepcopy(original)
        sol = angulos[fila["ordinal"]]
        motivo = sol.get("reason")
        pose = None
        # La orientación densa por sí sola no recupera una traslación inválida o ausente.
        # Las decisiones explícitas de restauración se conservan durante el ensayo.
        if original.get("review_decision"):
            motivo = "preserved_review_decision"
        elif original["status"] != "accepted":
            motivo = "baseline_translation_not_valid"
        elif sol["valid"]:
            pose = denso.pose_con_giro(original, sol["angle_deg"], cal["reference_meta"])
            if pose is None:
                motivo = "no_physical_translation"
        if pose is not None:
            H, W = original["metadata"]["analysis_shape"]
            centro = np.array([(W - 1) / 2, (H - 1) / 2, 1.0])
            limite = cal["profile"]["settings"]["max_translation_fraction"] * np.hypot(H, W)
            movimiento = (np.asarray(pose["matrix"]) @ centro - centro)[:2]
            if not np.isfinite(movimiento).all() or np.linalg.norm(movimiento) > limite:
                pose = None
                motivo = "capture_motion_limits"
        if pose is not None:
            for k in (
                "physical_geometry",
                "rotation_evidence",
                "inlier_anchors",
                "residual_analysis_px",
                "local_geometry_failure",
            ):
                fila.pop(k, None)
            fila.update(pose, status="accepted", model="rigid", reason="physical_consensus")
            fila["rotation_evidence"] = {
                "angle_deg": sol["angle_deg"],
                "method": "adaptive_dense_physical_geometry",
            }
            parametros_fusion(
                fila["matrix_source_to_reference_original"], cal["reference_meta"]["original_shape"]
            )
        fila["adaptive_estimation"] = {
            **sol,
            "applied": pose is not None,
            "fallback_reason": motivo if pose is None else None,
        }
        salida.append(fila)
    return salida


def ejecutar(trabajo, destino_ensayo, inicio, cantidad, progreso, control, video=True):
    """Crea un ensayo independiente de orientación física a partir de un trabajo guardado.

    Conserva el análisis base y comprueba sus huellas. Guarda comparación,
    medidas y proyecto del ensayo en un destino nuevo; los cuadros sin
    evidencia conservan su condición de revisión.
    """
    cv2.setNumThreads(1)
    motor.comprobar_cancelacion(control)
    estado = estabilizacion.abrir_estado(trabajo)
    base = Path(estado["job"]).resolve()
    especificacion = estado["spec"]
    if not estado["complete"] and not estado["paused"]:
        raise ValueError("Termina o pausa la estabilización antes de probar otro estimador.")
    destino = destino_seguro(destino_ensayo, especificacion["source_root"]).resolve()
    if destino.exists():
        raise FileExistsError("El ensayo necesita una carpeta nueva.")
    if destino.is_relative_to(base) or base.is_relative_to(destino):
        raise ValueError("El ensayo debe guardarse fuera del análisis de origen.")
    if inicio < 0 or cantidad < 1:
        raise ValueError("Selecciona al menos un fotograma.")
    filas = [f for f in estado["rows"] if inicio <= f["ordinal"] < inicio + cantidad]
    if [f["ordinal"] for f in filas] != list(range(inicio, inicio + cantidad)):
        raise ValueError("Elige un tramo consecutivo ya medido.")
    if especificacion.get("adaptive_estimator") or especificacion.get("experimental_estimator"):
        raise ValueError(
            "Compara desde la estabilización habitual, para evitar encadenar experimentos."
        )
    antes = huella_trabajo(base)
    archivos = inventario_fuente(especificacion)
    cal, perfil, ref, _ = cargar_calibracion(base / "calibration")
    config = replace(denso.Configuracion(), giro_max_grados=perfil["settings"]["max_rotation_deg"])
    candidatos = pares_candidatos(cal["anchors"])
    destino.mkdir(parents=True)
    guardar_json_atomico(destino / "estado_ensayo.json", {"state": "running", "parent": str(base)})
    instante = time.perf_counter()
    absolutas = []
    pares = []
    anterior = None
    previa = None

    def leer(f, validar_geometria=True):
        motor.comprobar_cancelacion(control)
        g, meta = motor.leer_preparado(
            especificacion["source_root"],
            archivos[f["ordinal"]],
            perfil["settings"]["max_width"],
            perfil.get("preparacion_imagen"),
        )
        if validar_geometria and (
            meta["original_shape"] != f.get("metadata", {}).get("original_shape")
            or g.shape != ref.shape
        ):
            return None
        return g

    try:
        for n, fila in enumerate(filas):
            actual = leer(fila)
            locales = []
            observaciones = fila.get("anchors", [])
            for k, a in enumerate(cal["anchors"]):
                motor.comprobar_cancelacion(control)
                delta = (
                    denso.desplazamiento_observado(observaciones[k])
                    if k < len(observaciones)
                    else None
                )
                q = (
                    denso.medir_orientacion(ref, actual, a, delta, config)
                    if actual is not None
                    else {"valid": False, "reason": "geometry_changed"}
                )
                locales.append({"frame": fila["ordinal"], "anchor": k, **q})
            absolutas.extend(consenso_absoluto(locales))
            hipotesis = []
            if (
                anterior is not None
                and actual is not None
                and previa["status"] == "accepted"
                and fila["status"] == "accepted"
                and fila["ordinal"] == previa["ordinal"] + 1
            ):
                for desde, hasta in candidatos:
                    motor.comprobar_cancelacion(control)
                    dp = denso.desplazamiento_observado(previa["anchors"][desde])
                    dc = denso.desplazamiento_observado(observaciones[hasta])
                    if dp is None or dc is None:
                        continue
                    a = denso.trasladar_ancla(cal["anchors"][desde], dp)
                    b = cal["anchors"][hasta]
                    origen = np.array(b.get("visible_hole_box", b["box"])[:2]) + dc
                    q = denso.medir_orientacion(
                        anterior,
                        actual,
                        a,
                        origen - np.array(a.get("visible_hole_box", a["box"])[:2]),
                        config,
                    )
                    hipotesis.append({"from_anchor": desde, "to_anchor": hasta, **q})
            if previa is not None:
                pares.append(
                    {
                        "previous": previa["ordinal"],
                        "frame": fila["ordinal"],
                        "hypotheses": hipotesis,
                    }
                )
            anterior = actual
            previa = fila
            progreso(
                round(70 * (n + 1) / cantidad),
                f"Geometría física: {n + 1}/{cantidad} · índice {fila['ordinal']}",
            )
        enlaces, direcciones = seleccionar_enlaces(pares, config)
        nuevas = resolver(filas, cal, absolutas, enlaces, config)
        motor.comprobar_cancelacion(control)
        if huella_trabajo(base) != antes:
            raise ValueError(
                "El análisis de origen cambió durante el ensayo. Repite desde un trabajo pausado o terminado."
            )
        shutil.copytree(base / "calibration", destino / "calibration")
        analisis = destino / "analysis"
        analisis.mkdir()
        hashes = {p.name: huella_archivo(p) for p in [Path(__file__), Path(denso.__file__)]}
        nuevo = copy.deepcopy(especificacion)
        nuevo["selection"] = {"start": inicio, "count": cantidad, "step": 1}
        nuevo["estimation_signature"] = huella_datos({"adaptive": hashes, "config": asdict(config)})
        nuevo["engine_code_digest"] = huella_datos(hashes)
        nuevo["adaptive_estimator"] = {
            "name": "physical_geometry_adaptive_experimental",
            "parent_job": str(base),
            "parent_run_hash": especificacion["run_hash"],
            "parent_artifacts": antes,
            "code": hashes,
            "config": asdict(config),
            "identity_windows": direcciones,
            "accepted_temporal_links": len(enlaces),
        }
        nuevo["execution"] = {
            **nuevo["execution"],
            "preview_enabled": video,
            "live_preview_enabled": True,
            "order": "measured physical geometry; locally verified transport identity; joint angular fit",
        }
        nuevo.pop("run_hash", None)
        nuevo["run_hash"] = huella_datos(nuevo)
        guardar_json_atomico(analisis / "run.json", nuevo)
        guardar_json_atomico(
            destino / "mediciones_adaptables.json",
            {"absolute": absolutas, "pairs": pares, "accepted_links": enlaces},
        )
        for n in range(0, cantidad, 32):
            guardar_json_atomico(analisis / f"batch_{n // 32:06d}.json", nuevas[n : n + 32])
        guardar_json_atomico(
            analisis / "segments.json", segmentar_registros(nuevas, perfil["settings"])
        )
        guardar_json_atomico(
            analisis / "progress.json",
            {
                "complete": False,
                "state": "preparing_preview",
                "processed": cantidad,
                "selected": cantidad,
            },
        )
        codificador = None
        fps = especificacion["execution"].get("preview_fps", 18)
        try:
            for n, fila in enumerate(nuevas):
                from .previsualizacion import par_original

                par = par_original(especificacion["source_root"], fila, ref.shape)
                guardar_par(destino, fila, par)
                if video:
                    if codificador is None:
                        codificador = motor.Video(
                            destino / "comparison.mp4",
                            par.shape,
                            fps,
                            {"ffmpeg": ejecutable("ffmpeg"), "encoder": "libx264"},
                            control=control,
                        )
                    codificador.write(par)
                progreso(
                    70 + round(29 * (n + 1) / cantidad),
                    f"Preparando comparación: {n + 1}/{cantidad}",
                )
            if codificador:
                codificador.close()
                codificador = None
        finally:
            if codificador:
                codificador.close(abort=True)
        if video:
            guardar_json_atomico(
                destino / "preview.json",
                {
                    "layout": 3,
                    "fps": fps,
                    "frames": cantidad,
                    "encoder": "libx264",
                    "run_hash": nuevo["run_hash"],
                    "review_digest": None,
                },
            )
        if huella_trabajo(base) != antes:
            raise ValueError("Cambió el trabajo de origen mientras se preparaba la comparación.")
        motivos = Counter(
            f["adaptive_estimation"]["fallback_reason"]
            for f in nuevas
            if not f["adaptive_estimation"]["applied"]
        )
        resumen = {
            "frames": cantidad,
            "applied": sum(f["adaptive_estimation"]["applied"] for f in nuevas),
            "fallback_reasons": dict(motivos),
            "valid_absolute_observations": sum(m.get("valid", False) for m in absolutas),
            "accepted_temporal_links": len(enlaces),
            "baseline_artifacts_unchanged": True,
            "seconds": time.perf_counter() - instante,
            "parent_job": str(base),
        }
        guardar_json_atomico(destino / "resumen_adaptable.json", resumen)
        guardar_json_atomico(
            analisis / "progress.json",
            {
                "complete": True,
                "state": "complete",
                "processed": cantidad,
                "selected": cantidad,
                "accepted": sum(f["status"] == "accepted" for f in nuevas),
                "preview_enabled": video,
                "preview_state": "ready" if video else "disabled",
            },
        )
        proyecto = destino / "comparacion.bisagra"
        guardar_proyecto(
            proyecto,
            {
                "source": especificacion["source_root"],
                "format": perfil["film_format"],
                "start": inicio,
                "count": cantidad,
                "whole": False,
                "reference": especificacion["execution"]["reference_index"],
                "workers": 1,
                "playback_fps": fps,
                "video_preview": video,
                "output": str(destino.parent),
            },
            str(destino),
        )
        guardar_json_atomico(destino / "estado_ensayo.json", {"state": "complete", **resumen})
        progreso(100, "Comparación guardada en una copia independiente.")
        return {"job": str(destino), "project": str(proyecto), "summary": resumen}
    except Exception as error:
        guardar_json_atomico(
            destino / "estado_ensayo.json",
            {
                "state": "cancelled" if isinstance(error, InterruptedError) else "failed",
                "error": str(error),
            },
        )
        raise
