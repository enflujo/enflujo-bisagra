"""Bounded source/export comparison around automatically selected survey events."""

import json
import math
import os
from pathlib import Path

os.environ.setdefault("MPLCONFIGDIR", str(Path(__file__).resolve().parents[2] / ".mpl-cache"))
import cv2
import matplotlib.pyplot as plt
import numpy as np

from herramientas.investigacion.comparar_resolve import hole, match
from herramientas.investigacion.inspeccionar_capturas import (
    ROOTS,
    dump,
    leer_analisis,
    previsualizacion,
)
from herramientas.investigacion.inspeccionar_resolve import DEST, MOV
from herramientas.investigacion.registro import estimate, perforation, warp


def main():
    profile = json.loads((Path(__file__).with_name("profiles.json")).read_text())["super8_local"]
    selected = json.loads((DEST / "selected_cases.json").read_text())
    cap = cv2.VideoCapture(str(MOV))
    summaries = []
    for number, case in enumerate(selected):
        center = round(case["seconds"] * 18)
        if center > 19800:
            continue
        start = max(0, center - 18)
        dest = DEST / f"case_{start:05d}"
        dest.mkdir(exist_ok=True)
        originals = [leer_analisis(ROOTS[0] / f"{i:05d}.dng") for i in range(start, start + 36)]
        good = [i for i, g in enumerate(originals) if perforation(g, profile)["valid"]]
        ref = originals[good[len(good) // 2]] if good else originals[18]
        writer = cv2.VideoWriter(
            str(dest / "comparison.mp4"), cv2.VideoWriter_fourcc(*"mp4v"), 18, (1518, 420)
        )
        rows = []
        for k, g in enumerate(originals):
            i = start + k
            n = math.ceil(i * 4 / 3)
            cap.set(cv2.CAP_PROP_POS_FRAMES, n)
            ok, bgr = cap.read()
            if not ok:
                raise RuntimeError("MOV decode failure")
            movie = cv2.cvtColor(cv2.resize(bgr, (1014, 760)), cv2.COLOR_BGR2GRAY)
            source = previsualizacion(g)
            registro = match(source, movie)
            methods, _ = estimate(ref, g, profile)
            hybrid = methods["hybrid"]
            corrected = (
                previsualizacion(warp(g, hybrid["correction"])) if hybrid["valid"] else source
            )
            row = {
                "source_frame": i,
                "mov_frame": n,
                "mov_seconds": n / 24,
                "source_to_export": registro,
                "source_hole": hole(source),
                "mov_hole": hole(movie),
                "prototype": hybrid,
            }
            rows.append(row)
            canvas = np.zeros((420, 1518, 3), np.uint8)
            for col, (img, label) in enumerate(
                [
                    (source, "DNG original"),
                    (movie, "Resolve"),
                    (
                        corrected,
                        "Prototipo: traslacion" if hybrid["valid"] else "Prototipo: REVISAR",
                    ),
                ]
            ):
                canvas[40:420, col * 506 : (col + 1) * 506] = cv2.cvtColor(
                    cv2.resize(img, (506, 380)), cv2.COLOR_GRAY2BGR
                )
                cv2.putText(
                    canvas,
                    label,
                    (col * 506 + 12, 25),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.6,
                    (255, 255, 255),
                    1,
                )
            writer.write(canvas)
            if k in [0, 18, 35]:
                cv2.imwrite(str(dest / f"comparison_{i:05d}.jpg"), canvas)
        writer.release()
        dump(dest / "measurements.json", rows)
        matched = [r for r in rows if r["source_to_export"]["valid"]]
        angles = [r["source_to_export"]["angle_source_to_mov_deg"] for r in matched]
        steps = [
            abs(
                b["source_to_export"]["angle_source_to_mov_deg"]
                - a["source_to_export"]["angle_source_to_mov_deg"]
            )
            for a, b in zip(rows, rows[1:])
            if a["source_to_export"]["valid"] and b["source_to_export"]["valid"]
        ]
        stats = {
            "source_start": start,
            "source_end": start + 35,
            "mov_seconds_start": math.ceil(start * 4 / 3) / 24,
            "matched": len(matched),
            "frames": 36,
            "angle_min": min(angles) if angles else None,
            "angle_max": max(angles) if angles else None,
            "max_adjacent_angle_change": max(steps) if steps else None,
            "prototype_accepted": sum(r["prototype"]["valid"] for r in rows),
            "median_inliers": float(np.median([r["source_to_export"]["inliers"] for r in matched]))
            if matched
            else None,
            "median_fit_error_original_px": 4
            * float(np.median([r["source_to_export"]["median_error_analysis_px"] for r in matched]))
            if matched
            else None,
        }
        summaries.append(stats)
        fig, axes = plt.subplots(2, 1, figsize=(11, 6), sharex=True)
        x = [r["source_frame"] for r in rows]
        axes[0].plot(
            x,
            [
                r["source_to_export"].get("angle_source_to_mov_deg", np.nan)
                if r["source_to_export"]["valid"]
                else np.nan
                for r in rows
            ],
            label="Rotación DNG → Resolve",
            color="crimson",
        )
        axes[0].axhline(0, color="steelblue", label="Rotación aplicada por prototipo: 0°")
        axes[0].set_ylabel("Grados")
        axes[0].legend()
        for field, label in [
            ("source_hole", "Perforación DNG"),
            ("mov_hole", "Perforación Resolve"),
        ]:
            axes[1].plot(
                x, [r[field]["angle"] if r[field]["valid"] else np.nan for r in rows], label=label
            )
        axes[1].set_ylabel("Inclinación respecto a vertical / °")
        axes[1].set_xlabel("Fotograma DNG")
        axes[1].legend()
        fig.suptitle(f"Comparación directa / MOV ~{case['seconds']:.1f} s")
        fig.tight_layout()
        fig.savefig(dest / "rotation_comparison.png", dpi=140)
        plt.close(fig)
        print(stats, flush=True)
    cap.release()
    dump(DEST / "case_summary.json", summaries)


if __name__ == "__main__":
    main()
