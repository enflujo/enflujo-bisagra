"""Comparación operativa y de bordes, respetando la base de cada referencia."""

import json
from collections import Counter

import numpy as np

from bisagra.entrada_salida import guardar_json_atomico

from .evaluar_preparacion_referencias import BASE, SALIDA


def error_bordes(frame, referencia, matriz):
    ref = {e["id"]: e for e in referencia["edges"] if e["valid"]}
    inversa = np.linalg.inv(matriz)
    errores = []
    for e in frame["edges"]:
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
                "normal_error_original_px": error,
                "bound_px": limite,
                "outside_bound": abs(error) > limite,
            }
        )
    if not errores:
        return None
    grupos = Counter(e["edge"].split("_")[0] for e in errores)
    pesos = [1 / grupos[e["edge"].split("_")[0]] for e in errores]
    return {
        "rms_px": float(
            np.sqrt(
                np.average([e["normal_error_original_px"] ** 2 for e in errores], weights=pesos)
            )
        ),
        "outside_bound": sum(e["outside_bound"] for e in errores),
        "edges": errores,
    }


def filas(carpeta):
    return {
        f["ordinal"]: f
        for p in carpeta.glob("ventana_*.json")
        for f in json.loads(p.read_text(encoding="utf-8"))
    }


def main():
    control = json.loads((SALIDA / "control/resumen.json").read_text(encoding="utf-8"))
    asistida = json.loads((SALIDA / "asistida/resumen.json").read_text(encoding="utf-8"))
    original = json.loads((BASE / "linea_base/resumen.json").read_text(encoding="utf-8"))
    medidas = json.loads(
        (BASE / "diagnostico_48/mediciones_independientes.json").read_text(encoding="utf-8")
    )
    por_id = {c["id"]: c for c in asistida["captures"]}
    operativo = []
    for c in original["captures"]:
        nuevo = por_id[c["id"]]
        operativo.append(
            {
                "id": c["id"],
                "baseline_accepted": c["accepted"],
                "assisted_accepted": nuevo["accepted"],
                "baseline_review": c["review"],
                "assisted_review": nuevo["review"],
                "baseline_unmeasured": c["unmeasured"],
                "assisted_unmeasured": nuevo["unmeasured"],
                "anchors_before": c.get("anchors"),
                "anchors_after": nuevo.get("anchors"),
                "reference_requested": nuevo.get("reference_requested"),
                "reference_selected": nuevo.get("reference_selected"),
            }
        )
    comparadas = []
    for c in medidas["captures"]:
        antes = filas(BASE / "linea_base" / c["id"])
        despues = filas(SALIDA / "asistida" / c["id"])
        ref = next(f for f in c["frames"] if f["ordinal"] == c["reference_ordinal"])
        ref_nueva = despues.get(c["reference_ordinal"])
        base = None
        if ref_nueva and ref_nueva["status"] == "accepted":
            base = np.linalg.inv(np.array(ref_nueva["matrix_source_to_reference_original"]))
        cuadros = []
        for f in c["frames"]:
            a = antes.get(f["ordinal"])
            b = despues.get(f["ordinal"])
            r = {
                "ordinal": f["ordinal"],
                "self_reference": f["ordinal"] == c["reference_ordinal"],
                "baseline_status": a["status"] if a else "unmeasured",
                "assisted_status": b["status"] if b else "unmeasured",
            }
            if a and a["status"] == "accepted":
                r["baseline_edges"] = error_bordes(
                    f, ref, np.array(a["matrix_source_to_reference_original"])
                )
            if base is not None and b and b["status"] == "accepted":
                # Ambas matrices llevan al nuevo destino. Componer con la
                # inversa de la referencia anotada permite comparar en su base.
                r["assisted_edges"] = error_bordes(
                    f, ref, base @ np.array(b["matrix_source_to_reference_original"])
                )
            cuadros.append(r)
        comparadas.append(
            {
                "id": c["id"],
                "annotated_reference_accepted_after": base is not None,
                "frames": cuadros,
            }
        )
    comunes = [
        f
        for c in comparadas
        for f in c["frames"]
        if not f["self_reference"] and f.get("baseline_edges") and f.get("assisted_edges")
    ]
    resumen = {
        "baseline": {
            k: original[k] for k in ("accepted", "review", "unmeasured_calibration_failure")
        },
        "assisted": {k: asistida[k] for k in ("accepted", "review", "unmeasured")},
        "control_matches_statuses": control["accepted"] == original["accepted"]
        and control["review"] == original["review"],
        "control_max_corner_change_original_px": max(
            c.get("corner_difference_original_px") or c.get("matrix_max_difference", 0)
            for c in control["captures"]
        ),
        "paired_annotated_frames": len(comunes),
        "paired_baseline_rms_p50_p95_px": np.percentile(
            [f["baseline_edges"]["rms_px"] for f in comunes], [50, 95]
        ).tolist()
        if comunes
        else None,
        "paired_assisted_rms_p50_p95_px": np.percentile(
            [f["assisted_edges"]["rms_px"] for f in comunes], [50, 95]
        ).tolist()
        if comunes
        else None,
        "paired_frames_outside_bound_before": sum(
            f["baseline_edges"]["outside_bound"] > 0 for f in comunes
        ),
        "paired_frames_outside_bound_after": sum(
            f["assisted_edges"]["outside_bound"] > 0 for f in comunes
        ),
        "scope": "Zonas declaradas por operador y búsqueda en tres referencias; no superioridad automática o precisión universal.",
        "reserve_evaluated": False,
    }
    guardar_json_atomico(
        SALIDA / "comparacion.json",
        {"summary": resumen, "captures": operativo, "independent_edge_comparison": comparadas},
    )
    print(json.dumps(resumen, ensure_ascii=False))
    for c in operativo:
        print(json.dumps(c, ensure_ascii=False))


if __name__ == "__main__":
    main()
