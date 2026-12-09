"""Bounded seguimiento diagnosis; never schedules a whole-reel analysis."""

import json
import shutil
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

from bisagra.detectores import localizar
from bisagra.entrada_salida import guardar_json_atomico, inventario
from bisagra.geometria import ajustar_geometria
from bisagra.proceso import cargar_calibracion, registros
from bisagra_escritorio import motor
from bisagra_escritorio.exportacion import ejecutar_comando

RAIZ = Path(__file__).resolve().parent
OUT = RAIZ / "results" / "tracking_improvement"


def edge_center(g, predicted, size):
    """Independent 1D edge-profile measurement, not a correlation/template score."""
    cx, cy = predicted
    hw, hh = size
    h, w = g.shape
    if not (hw / 2 + 3 < cx < w - hw / 2 - 3 and hh / 2 + 3 < cy < h - hh / 2 - 3):
        return None

    def peak(profile, expected, positive):
        smooth = cv2.GaussianBlur(np.float32(profile)[None, :], (0, 0), 1).ravel()
        derivative = np.gradient(smooth) * (1 if positive else -1)
        lo, hi = max(1, round(expected) - 20), min(len(profile) - 1, round(expected) + 21)
        # Dirt can add an inner ridge, and clear leader can expose the film edge.
        # Choose the local peak nearest the calibrated rim, not simply the strongest
        # or first one. This is a bounded consistency check, not ground truth.
        candidatas = [
            i
            for i in range(lo, hi)
            if derivative[i] >= derivative[i - 1]
            and derivative[i] > derivative[i + 1]
            and derivative[i] >= max(0.03, 0.5 * float(np.max(derivative[lo:hi])))
        ]
        if not candidatas:
            return None
        i = min(candidatas, key=lambda i: abs(i - expected))
        if i in (lo, hi - 1) or derivative[i] < 0.03:
            return None
        a, b, c = derivative[i - 1 : i + 2]
        den = a - 2 * b + c
        return i + (float(0.5 * (a - c) / den) if abs(den) > 1e-8 else 0)

    vertical = np.median(g[round(cy - hh * 0.22) : round(cy + hh * 0.22)], axis=0)
    horizontal = np.median(g[:, round(cx - hw * 0.22) : round(cx + hw * 0.22)], axis=1)
    izquierda = peak(vertical, cx - hw / 2, True)
    r = peak(vertical, cx + hw / 2, False)
    t = peak(horizontal, cy - hh / 2, True)
    b = peak(horizontal, cy + hh / 2, False)
    if None in (izquierda, r, t, b):
        return None
    return np.array([(izquierda + r) / 2, (t + b) / 2])


def main():
    cv2.setNumThreads(1)
    cancelacion = threading.Event()
    OUT.mkdir(exist_ok=True)
    old_job = RAIZ / "results" / "bidirectional_real_20261110_104144"
    old_rows = list(registros(old_job / "analisis_reducido"))
    old_spec = json.loads((old_job / "analisis_reducido" / "run.json").read_text())
    root = old_spec["source_root"]
    entries = {r["source"]["name"]: r for r in old_rows}
    original_read = motor.leer_verificado

    def cached_read(source, entry, width=1200):
        name = entry["name"]
        cached = OUT / "cache" / (Path(name).stem + ".npy")
        if (
            str(Path(source).resolve()) == str(Path(root).resolve())
            and name in entries
            and width == 1200
        ):
            stat = (Path(source) / name).stat()
            if (
                entry != entries[name]["source"]
                or stat.st_size != entry["size"]
                or stat.st_mtime_ns != entry["mtime_ns"]
            ):
                raise ValueError("Source changed since diagnostic cache")
            return np.load(cached), entries[name]["metadata"]
        return original_read(source, entry, width)

    output = OUT / ("validated_96_" + time.strftime("%Y%m%d_%H%M%S"))
    with patch.object(motor, "leer_verificado", cached_read):
        proposal = motor.detectar(
            root, 0, 96, "super8", 8, lambda *a: None, cancelacion, indice_referencia=24
        )
        # The original diagnosis selected anchor 0; keep the same anchor to isolate the fix.
        result = motor.ejecutar(
            proposal, [0], output, 8, 18, motor.detectar_equipo(), lambda *a: None, cancelacion
        )
    new_rows = result["rows"]
    reference = np.load(OUT / "cache" / "00024.npy")
    cal, profile, _, patches = cargar_calibracion(output / "calibration")
    anchor = cal["anchors"][0]
    measured_ref = edge_center(reference, anchor["center"], anchor["hole_size"])
    errors = []
    old_errors = []
    changes = []
    scale = np.diag(np.asarray(cal["reference_meta"]["analysis_to_original"]))[:2]
    for old, new in zip(old_rows, new_rows):
        if new["status"] != "accepted":
            continue
        shift = np.asarray(new["matrix"])[:2, 2]
        predicted = np.asarray(anchor["center"]) - shift
        measured = edge_center(
            np.load(OUT / "cache" / (Path(new["source"]["name"]).stem + ".npy")),
            predicted,
            anchor["hole_size"],
        )
        if measured is not None:
            errors.append(
                {
                    "file": new["source"]["name"],
                    "residual_original_px": ((measured + shift - measured_ref) * scale).tolist(),
                }
            )
            if old["status"] == "accepted":
                old_errors.append(
                    ((measured + np.asarray(old["matrix"])[:2, 2] - measured_ref) * scale).tolist()
                )
        if old["status"] == "accepted":
            changes.append(
                float(
                    np.linalg.norm(
                        (np.asarray(new["matrix"])[:2, 2] - np.asarray(old["matrix"])[:2, 2])
                        * scale
                    )
                )
            )

    def stats(values):
        a = np.linalg.norm(values, axis=1)
        return {
            "n": len(a),
            "median_px": float(np.median(a)),
            "p95_px": float(np.percentile(a, 95)),
            "max_px": float(max(a)),
        }

    informe = {
        "baseline_accepted": sum(r["status"] == "accepted" for r in old_rows),
        "new_accepted": sum(r["status"] == "accepted" for r in new_rows),
        "new_review": [r["source"]["name"] for r in new_rows if r["status"] != "accepted"],
        "job": str(output),
        "thresholds_unchanged": profile["settings"]
        == old_spec["calibration"]["profile"]["settings"],
        "independent_edge_profile_residual": stats([e["residual_original_px"] for e in errors]),
        "edge_measurements": errors,
        "edge_check_note": "local peaks nearest calibrated rim in median edge profiles; independent of correlation, not annotated ground truth",
        "old_accepted_edge_residual": stats(old_errors),
        "shared_accepted_matrix_change_px": {
            "median": float(np.median(changes)),
            "max": float(max(changes)),
        },
    }
    shared = {r["source"]["name"] for r in old_rows if r["status"] == "accepted"}
    informe["new_shared_edge_residual"] = stats(
        [e["residual_original_px"] for e in errors if e["file"] in shared]
    )
    opened = motor.abrir_trabajo(output)
    probe = json.loads(
        ejecutar_comando(
            [
                shutil.which("ffprobe"),
                "-v",
                "error",
                "-count_frames",
                "-show_streams",
                "-of",
                "json",
                str(output / "comparison.mp4"),
            ],
            cancelacion,
        )
    )["streams"][0]
    assert (
        int(probe["nb_read_frames"]) == 96
        and probe["avg_frame_rate"] == "18/1"
        and len(opened["rows"]) == 96
    )
    ejecutar_comando(
        [
            shutil.which("ffmpeg"),
            "-v",
            "error",
            "-nostdin",
            "-xerror",
            "-i",
            str(output / "comparison.mp4"),
            "-f",
            "null",
            "-",
        ],
        cancelacion,
    )
    informe["preview_verification"] = {
        "frames": 96,
        "fps": probe["avg_frame_rate"],
        "decode_all_frames": True,
        "opens_in_native_app": True,
    }
    guardar_json_atomico(OUT / "validation.json", informe)
    print("MAIN", {k: v for k, v in informe.items() if k != "edge_measurements"}, flush=True)
    # Held-out windows: new files are cached once, then compare both algorithms on identical pixels.
    windows = [
        ("a_next", root, 96, 24, old_job / "calibration"),
        ("a_middle", root, 10000, 24, old_job / "calibration"),
        ("a_end", root, 19816, 24, old_job / "calibration"),
        (
            "b_first",
            str(RAIZ / "datos_locales" / "captura_b"),
            0,
            24,
            RAIZ / "results" / "desktop_validation_b" / "calibration",
        ),
    ]
    holdouts = {}
    for name, source, start, count, calpath in windows:
        hc, hp, hr, ht = cargar_calibracion(calpath)
        files = inventario(source)[start : start + count]
        cache = OUT / "holdout_cache" / name
        cache.mkdir(parents=True, exist_ok=True)

        def analizar(pair):
            i, entry = pair
            path = cache / (Path(entry["name"]).stem + ".npy")
            if path.exists():
                g = np.load(path)
            else:
                g, _ = original_read(source, entry)
                np.save(path, g)
            before = [localizar(g, t, a, hp["settings"]) for a, t in zip(hc["anchors"], ht)]
            after = [
                localizar(g, t, {**a, "search_halo": True}, hp["settings"])
                for a, t in zip(hc["anchors"], ht)
            ]
            return {
                "ordinal": start + i,
                "file": entry["name"],
                "old": ajustar_geometria(before, g.shape, hp["settings"]),
                "new": ajustar_geometria(after, g.shape, hp["settings"]),
            }

        with ThreadPoolExecutor(max_workers=8) as pool:
            rows = list(pool.map(analizar, enumerate(files)))
        holdouts[name] = {
            "old_accepted": sum(r["old"]["status"] == "accepted" for r in rows),
            "new_accepted": sum(r["new"]["status"] == "accepted" for r in rows),
            "count": len(rows),
            "rows": rows,
        }
        ha = hc["anchors"][0]
        hs = np.diag(hc["reference_meta"]["analysis_to_original"])[:2]
        rc = edge_center(hr, ha["center"], ha["hole_size"])
        residuals = []
        unmeasurable = []
        for row in rows:
            if row["new"]["status"] != "accepted":
                continue
            image = np.load(cache / (Path(row["file"]).stem + ".npy"))
            m = np.asarray(row["new"]["matrix"])
            pred = np.asarray(ha["center"]) - m[:2, 2]
            measured = edge_center(image, pred, ha["hole_size"])
            if measured is None or rc is None:
                unmeasurable.append(row["file"])
                continue
            residuals.append(((measured + m[:2, 2] - rc) * hs).tolist())
        holdouts[name]["edge_check"] = {
            **(stats(residuals) if residuals else {"n": 0}),
            "unmeasurable": unmeasurable,
        }
        print(
            "HOLDOUT",
            name,
            holdouts[name]["old_accepted"],
            holdouts[name]["new_accepted"],
            flush=True,
        )
        guardar_json_atomico(OUT / "holdout_validation.json", holdouts)


if __name__ == "__main__":
    main()
