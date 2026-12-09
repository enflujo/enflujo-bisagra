"""Compara mediciones físicas independientes ya congeladas con la línea base.

El error informado es de alineación de bordes anotados; no error verdadero de
movimiento de cámara ni prueba de que perforaciones diferentes sean idénticas.
"""

import argparse
import json
from collections import Counter

import cv2
import numpy as np
from PIL import Image, ImageDraw

from bisagra.entrada_salida import guardar_json_atomico, huella_datos

from .diagnosticar_corpus import CORPUS, SALIDA, leer_verde, medir_banda, seleccion_fija


def punto(vertical, horizontal):
    a = vertical["slope"]
    c = horizontal["slope"]
    A = np.array([[1.0, -a], [-c, 1.0]])
    inversa = np.linalg.inv(A)
    q = inversa @ np.array([vertical["intercept"], horizontal["intercept"]])
    u = np.abs(inversa) @ np.array(
        [vertical["uncertainty_original_px"], horizontal["uncertainty_original_px"]]
    )
    return {"xy": q.tolist(), "bound_xy": u.tolist()}


def puntos_de_bordes(frame):
    bordes = {b["id"]: b for b in frame["edges"] if b["valid"]}
    puntos = {}
    for grupo in ("superior", "inferior"):
        for ladox in ("izquierda", "derecha"):
            for ladoy in ("superior", "inferior"):
                x = bordes.get(grupo + "_" + ladox)
                y = bordes.get(grupo + "_" + ladoy)
                if x and y:
                    puntos[grupo + "_" + ladox + "_" + ladoy] = {"region": grupo, **punto(x, y)}
    return puntos


def ajuste_rigido(p, q, pesos):
    w = pesos / pesos.sum()
    pc = w @ p
    qc = w @ q
    u, _, vt = np.linalg.svd((p - pc).T @ (w[:, None] * (q - qc)))
    R = vt.T @ u.T
    if np.linalg.det(R) < 0:
        vt[-1] *= -1
        R = vt.T @ u.T
    return R, qc - R @ pc


def controles_sinteticos(seleccion, anotacion, mediciones):
    resultados = []
    for c in seleccion["captures"]:
        if not anotacion["bands"][c["id"]]:
            continue
        f = next(f for f in c["frames"] if f["ordinal"] == c["reference_ordinal"])
        g = leer_verde(c, f)
        ref = next(
            f
            for x in mediciones["captures"]
            if x["id"] == c["id"]
            for f in x["frames"]
            if f["ordinal"] == c["reference_ordinal"]
        )
        por_id = {b["id"]: b for b in ref["edges"]}
        for dx, dy in ((1, 0), (0, 2), (-3, 1)):
            actual = np.roll(g, (dy, dx), axis=(0, 1))
            errores = []
            for b in anotacion["bands"][c["id"]]:
                r = por_id[b["id"]]
                m = medir_banda(actual, b, anotacion["method"])
                if not r["valid"] or not m["valid"]:
                    continue
                esperado = (
                    2 * dx - r["slope"] * 2 * dy
                    if b["axis"] == "x"
                    else 2 * dy - r["slope"] * 2 * dx
                )
                error = m["position_at_band_center"] - r["position_at_band_center"] - esperado
                errores.append({"edge": b["id"], "error_original_px": float(error)})
            resultados.append(
                {
                    "id": c["id"],
                    "known_translation_original_px": [2 * dx, 2 * dy],
                    "errors": errores,
                }
            )
    guardar_json_atomico(
        SALIDA / "controles_sinteticos.json",
        {
            "purpose": "Verificar respuesta del instrumento a traslaciones conocidas sin inferir precisión sobre movimiento original.",
            "tests": resultados,
        },
    )
    return resultados


def lamina_sin_pose(seleccion):
    captura = next(c for c in seleccion["captures"] if c["id"] == "C038")
    hoja = Image.new("RGB", (1800, 1120), "#202020")
    draw = ImageDraw.Draw(hoja)
    for j, f in enumerate(captura["frames"]):
        g = leer_verde(captura, f)
        lo, hi = np.percentile(g, [0.5, 99.8])
        x = (j % 6) * 300
        y = (j // 6) * 560
        for k, zona in enumerate((g[:250, :220], g[-250:, :220])):
            im = Image.fromarray(
                np.uint8(np.clip((zona - lo) / max(float(hi - lo), 0.001), 0, 1) ** 0.5 * 255)
            ).convert("RGB")
            hoja.paste(im, (x + 30, y + 35 + k * 260))
        draw.text((x + 8, y + 8), f"C038 ordinal {f['ordinal']}", fill="white")
    hoja.save(SALIDA / "C038_visibilidad_esquinas.jpg", quality=94)


def main():
    if (SALIDA / "comparacion.json").exists():
        raise FileExistsError("La comparación ya existe; no se sobrescribe.")
    seleccion = seleccion_fija()
    anotacion = json.loads((SALIDA / "anotaciones.json").read_text(encoding="utf-8"))
    mediciones = json.loads((SALIDA / "mediciones_independientes.json").read_text(encoding="utf-8"))
    copia = dict(mediciones)
    firma = copia.pop("measurement_digest")
    assert huella_datos(copia) == firma
    assert mediciones["annotation_digest"] == anotacion["annotation_digest"]
    comparadas = []
    for c in mediciones["captures"]:
        ref = next(f for f in c["frames"] if f["ordinal"] == c["reference_ordinal"])
        puntos_ref = puntos_de_bordes(ref)
        filas = {
            f["ordinal"]: f
            for ruta in (CORPUS / "linea_base" / c["id"]).glob("ventana_*.json")
            for f in json.loads(ruta.read_text(encoding="utf-8"))
        }
        cuadros = []
        for f in c["frames"]:
            row = filas.get(f["ordinal"])
            actual = puntos_de_bordes(f)
            claves = sorted(set(actual) & set(puntos_ref))
            r = {
                "ordinal": f["ordinal"],
                "self_reference": f["ordinal"] == c["reference_ordinal"],
                "baseline_status": row["status"] if row else "unmeasured",
                "common_physical_points": len(claves),
                "measured_edges": sum(b["valid"] for b in f["edges"]),
                "missing_edge_measurements": [b["id"] for b in f["edges"] if not b["valid"]],
                "independent_points": actual,
                "baseline_points": puntos_ref,
            }
            if claves:
                p = np.array([actual[k]["xy"] for k in claves])
                q = np.array([puntos_ref[k]["xy"] for k in claves])
                grupos = [actual[k]["region"] for k in claves]
                cuentas = Counter(grupos)
                pesos = np.array([1 / cuentas[g] for g in grupos])
                r["independent_regions"] = len(cuentas)
                r["region_mean_displacement_original_px"] = {
                    g: np.mean(
                        [actual[k]["xy"] for k in claves if actual[k]["region"] == g], axis=0
                    ).tolist()
                    for g in cuentas
                }
                for g in cuentas:
                    ids = [i for i, k in enumerate(claves) if actual[k]["region"] == g]
                    r["region_mean_displacement_original_px"][g] = (
                        (p[ids] - q[ids]).mean(axis=0).tolist()
                    )
                if len(claves) >= 2:
                    R, t = ajuste_rigido(p, q, pesos)
                    errores = np.linalg.norm(p @ R.T + t - q, axis=1)
                    r["best_rigid_annotated_point_rms_px"] = float(
                        np.sqrt(np.average(errores**2, weights=pesos))
                    )
                    r["best_rigid_angle_diagnostic_deg"] = float(
                        np.degrees(np.arctan2(R[1, 0], R[0, 0]))
                    )
                    r["angle_is_true_pose"] = False
                if row and row["status"] == "accepted":
                    m = np.array(row["matrix_source_to_reference_original"])
                    diferencias = p @ m[:2, :2].T + m[:2, 2] - q
                    bound = np.array(
                        [
                            np.abs(m[:2, :2]) @ actual[k]["bound_xy"] + puntos_ref[k]["bound_xy"]
                            for k in claves
                        ]
                    )
                    r["baseline_annotation_rms_px"] = float(
                        np.sqrt(np.average(np.sum(diferencias**2, axis=1), weights=pesos))
                    )
                    r["baseline_annotation_max_px"] = float(
                        np.max(np.linalg.norm(diferencias, axis=1))
                    )
                    r["points_outside_operational_bound"] = int(
                        np.sum(np.any(np.abs(diferencias) > bound, axis=1))
                    )
                    r["point_comparison"] = [
                        {
                            "id": k,
                            "delta_xy_original_px": d.tolist(),
                            "operational_bound_xy": b.tolist(),
                        }
                        for k, d, b in zip(claves, diferencias, bound)
                    ]
            cuadros.append(r)
        comparadas.append({"id": c["id"], "frames": cuadros})
    sinteticos = controles_sinteticos(seleccion, anotacion, mediciones)
    lamina_sin_pose(seleccion)
    evaluables = [
        f
        for c in comparadas
        for f in c["frames"]
        if not f["self_reference"] and "baseline_annotation_rms_px" in f
    ]
    errores = [abs(e["error_original_px"]) for t in sinteticos for e in t["errors"]]
    resumen = {
        "selected": 48,
        "accepted_nonreference_with_independent_points": len(evaluables),
        "frames_with_any_annotated_point_outside_operational_bound": sum(
            f["points_outside_operational_bound"] > 0 for f in evaluables
        ),
        "synthetic_translation_checks": len(errores),
        "synthetic_abs_error_p50_p95_max_px": np.percentile(errores, [50, 95, 100]).tolist(),
        "interpretation": "Desacuerdo con bordes anotados no equivale por sí solo a corrección falsa o error de pose. No hay verdad terreno externa de transporte.",
        "motor_changed": False,
        "reserve_evaluated": False,
    }
    guardar_json_atomico(
        SALIDA / "comparacion.json",
        {
            "selection_digest": seleccion["selection_digest"],
            "measurement_digest": mediciones["measurement_digest"],
            "summary": resumen,
            "captures": comparadas,
        },
    )
    print(json.dumps(resumen, ensure_ascii=False))
    for c in comparadas:
        print(c["id"])
        for f in c["frames"]:
            print(
                json.dumps(
                    {
                        k: v
                        for k, v in f.items()
                        if k not in ("independent_points", "baseline_points", "point_comparison")
                    },
                    ensure_ascii=False,
                )
            )


def comparar_normales():
    """Métrica principal: bordes realmente muestreados, sin extrapolar esquinas.

    Los vértices virtuales del primer diagnóstico extrapolan rectas cortas;
    no se usan para afirmar precisión o clasificar falsos registros.
    """
    destino = SALIDA / "comparacion_normales.json"
    if destino.exists():
        raise FileExistsError("La comparación normal ya existe.")
    medidas = json.loads((SALIDA / "mediciones_independientes.json").read_text(encoding="utf-8"))
    resultados = []
    for c in medidas["captures"]:
        referencia = next(f for f in c["frames"] if f["ordinal"] == c["reference_ordinal"])
        ref = {e["id"]: e for e in referencia["edges"] if e["valid"]}
        rows = {
            f["ordinal"]: f
            for ruta in (CORPUS / "linea_base" / c["id"]).glob("ventana_*.json")
            for f in json.loads(ruta.read_text(encoding="utf-8"))
        }
        frames = []
        for f in c["frames"]:
            row = rows.get(f["ordinal"])
            errores = []
            if row and row["status"] == "accepted":
                M = np.array(row["matrix_source_to_reference_original"])
                inversa = np.linalg.inv(M)
                for e in f["edges"]:
                    if not e["valid"] or e["id"] not in ref:
                        continue
                    r = ref[e["id"]]
                    t = r["tangent_center"]
                    pos = r["slope"] * t + r["intercept"]
                    q = np.array([pos, t, 1.0]) if e["axis"] == "x" else np.array([t, pos, 1.0])
                    origen = inversa @ q
                    actual_t = origen[1 if e["axis"] == "x" else 0]
                    roi = e["roi_original"]
                    t0, t1 = (roi[1], roi[3]) if e["axis"] == "x" else (roi[0], roi[2])
                    if not t0 <= actual_t <= t1:
                        errores.append({"edge": e["id"], "state": "outside_annotated_band"})
                        continue
                    linea = (
                        np.array([1.0, -e["slope"], -e["intercept"]])
                        if e["axis"] == "x"
                        else np.array([-e["slope"], 1.0, -e["intercept"]])
                    )
                    transformada = inversa.T @ linea
                    error = float(transformada @ q / np.linalg.norm(transformada[:2]))
                    factor = 1 + 2 * abs(actual_t - e["tangent_center"]) / (t1 - t0)
                    limite = float(
                        e["uncertainty_original_px"] * factor / np.sqrt(1 + e["slope"] ** 2)
                        + r["uncertainty_original_px"] / np.sqrt(1 + r["slope"] ** 2)
                    )
                    errores.append(
                        {
                            "edge": e["id"],
                            "state": "compared",
                            "normal_alignment_error_original_px": error,
                            "operational_bound_original_px": limite,
                            "outside_bound": abs(error) > limite,
                        }
                    )
            buenas = [e for e in errores if e["state"] == "compared"]
            grupos = Counter(e["edge"].split("_")[0] for e in buenas)
            peso = np.array([1 / grupos[e["edge"].split("_")[0]] for e in buenas])
            rms = (
                float(
                    np.sqrt(
                        np.average(
                            [e["normal_alignment_error_original_px"] ** 2 for e in buenas],
                            weights=peso,
                        )
                    )
                )
                if buenas
                else None
            )
            frames.append(
                {
                    "ordinal": f["ordinal"],
                    "self_reference": f["ordinal"] == c["reference_ordinal"],
                    "baseline_status": row["status"] if row else "unmeasured",
                    "normal_rms_original_px": rms,
                    "edges_outside_operational_bound": sum(e["outside_bound"] for e in buenas),
                    "edge_comparison": errores,
                }
            )
        resultados.append({"id": c["id"], "frames": frames})
    evaluables = [
        f
        for c in resultados
        for f in c["frames"]
        if not f["self_reference"] and f["normal_rms_original_px"] is not None
    ]
    resumen = {
        "evaluated_accepted_nonreference_frames": len(evaluables),
        "frames_with_edge_disagreement_beyond_operational_bound": sum(
            f["edges_outside_operational_bound"] > 0 for f in evaluables
        ),
        "true_pose_error": "not_identifiable_from_these_annotations_alone",
        "false_accepted_rate": "not_certified",
        "virtual_corner_metrics": "Diagnostic only; extrapolation of short lines makes their precision unsuitable as primary metric.",
        "primary_metric": "Normal distance of transformed line to reference at an annotated tangent coordinate inside both sampling bands.",
    }
    guardar_json_atomico(
        destino,
        {
            "measurement_digest": medidas["measurement_digest"],
            "summary": resumen,
            "captures": resultados,
        },
    )
    print(json.dumps(resumen, ensure_ascii=False))
    for c in resultados:
        rms = [
            f["normal_rms_original_px"]
            for f in c["frames"]
            if not f["self_reference"] and f["normal_rms_original_px"] is not None
        ]
        print(
            c["id"],
            np.percentile(rms, [50, 95, 100]).tolist()
            if rms
            else "sin matriz o anotación inequívoca",
        )


def diagnosticar_deteccion():
    """Controles del detector vigente; no altera calibraciones de línea base."""
    destino = SALIDA / "diagnostico_deteccion.json"
    if destino.exists():
        raise FileExistsError("El control de detección ya existe.")
    from bisagra.detectores import calibrar_referencia, localizar, preparar_referencia
    from bisagra.perfiles import PREDETERMINADOS
    from bisagra_escritorio.motor import candidatas

    seleccion = seleccion_fija()
    resultados = {}
    cv2.setNumThreads(1)
    c = next(c for c in seleccion["captures"] if c["id"] == "C077")
    f = next(f for f in c["frames"] if f["ordinal"] == c["reference_ordinal"])
    verde = leer_verde(c, f)
    g = cv2.resize(
        verde, (1200, round(verde.shape[0] * 1200 / verde.shape[1])), interpolation=cv2.INTER_AREA
    )
    propuestas = candidatas(g, "super8")
    ancla = {
        "id": "anotacion_fisica_inferior",
        "kind": "perforation",
        "polarity": "bright",
        "roi": [0.26, 0.54, 0.40, 0.76],
        "search_halo": True,
    }
    info, template = calibrar_referencia(g, ancla)
    preparada = preparar_referencia(template, info)
    centro = np.asarray(info["center"]) / np.array([g.shape[1], g.shape[0]])
    cx, cy = centro
    admitido = bool(cx < 0.24 or cx > 0.76 or cy < 0.18 or cy > 0.82)
    validaciones = []
    ajustes = {**PREDETERMINADOS, "model": "physical-auto"}
    for f in c["frames"]:
        verde = leer_verde(c, f)
        actual = cv2.resize(verde, g.shape[::-1], interpolation=cv2.INTER_AREA)
        medida = localizar(actual, template, preparada, ajustes)
        validaciones.append(
            {
                "ordinal": f["ordinal"],
                "valid": medida["valid"],
                "reason": medida.get("reason"),
                "displacement": medida.get("displacement"),
            }
        )
    resultados["C077"] = {
        "automatic_proposals": len(propuestas),
        "manual_roi_for_diagnostic_only": ancla["roi"],
        "manual_calibration_succeeded": True,
        "manual_anchor_normalized_center": centro.tolist(),
        "passes_current_position_filter": admitido,
        "lower_anchor_validation": validaciones,
        "production_pipeline_modified": False,
        "interpretation": "El contorno es calibrable y reconocible; la franja posicional lo excluye antes de esa validación.",
    }
    c = next(c for c in seleccion["captures"] if c["id"] == "C038")
    conteos = []
    for f in c["frames"]:
        verde = leer_verde(c, f)
        g = cv2.resize(
            verde,
            (1200, round(verde.shape[0] * 1200 / verde.shape[1])),
            interpolation=cv2.INTER_AREA,
        )
        propuestas = candidatas(g, "8mm")
        conteos.append(
            {
                "ordinal": f["ordinal"],
                "candidate_count": len(propuestas),
                "candidate_visible_boxes": [
                    i.get("visible_hole_box", i["box"]) for _, i, _ in propuestas
                ],
            }
        )
    resultados["C038"] = {
        "single_frame_candidate_counts": conteos,
        "pose_or_temporal_calibration_evaluated": False,
        "interpretation": "Las propuestas por cuadro son diagnósticos, no referencias validadas ni verdad geométrica.",
    }
    guardar_json_atomico(destino, resultados)
    print(json.dumps(resultados, ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--normales", action="store_true")
    parser.add_argument("--deteccion", action="store_true")
    args = parser.parse_args()
    if args.deteccion:
        diagnosticar_deteccion()
    elif args.normales:
        comparar_normales()
    else:
        main()
