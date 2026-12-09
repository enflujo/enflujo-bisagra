"""Independent subpixel line fits to the two straight sides of each hole."""

import json
import os
from pathlib import Path

os.environ.setdefault("MPLCONFIGDIR", str(Path(__file__).resolve().parents[2] / ".mpl-cache"))
import cv2
import matplotlib
import numpy as np

matplotlib.use("Agg")
import matplotlib.pyplot as plt

from herramientas.investigacion.inspeccionar_capturas import (
    ROOTS,
    dump,
    leer_analisis,
    previsualizacion,
)
from herramientas.investigacion.inspeccionar_resolve import DEST, MOV


def side_angle(image):
    g = image.astype(np.float32) / 255
    h, w = g.shape
    contours, _ = cv2.findContours(
        np.uint8(g[:, : int(w * 0.23)] > 0.7) * 255, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE
    )
    candidatas = []
    for c in contours:
        x, y, bw, bh = cv2.boundingRect(c)
        if (
            x > 2
            and 0.07 * w < bw < 0.18 * w
            and 0.13 * h < bh < 0.29 * h
            and y > 0
            and y + bh < h
            and cv2.contourArea(c) / (bw * bh) > 0.78
        ):
            candidatas.append((x, y, bw, bh))
    if len(candidatas) != 1:
        return {"valid": False}
    x, y, bw, bh = candidatas[0]
    ys = np.arange(y + int(0.25 * bh), y + int(0.75 * bh))
    smooth = cv2.GaussianBlur(g, (5, 5), 0.7)
    grad = np.diff(smooth, axis=1)
    results = []
    for edge, sign in [(x, 1), (x + bw - 1, -1)]:
        points = []
        for yy in ys:
            a = max(0, edge - 12)
            b = min(w - 1, edge + 13)
            v = grad[yy, a:b] * sign
            peak = int(np.argmax(v))
            lo = max(0, peak - 2)
            hi = min(len(v), peak + 3)
            weights = np.maximum(v[lo:hi], 0)
            if weights.sum() < 0.04:
                continue
            xx = float(np.dot(np.arange(a + lo, a + hi) + 0.5, weights) / weights.sum())
            points.append((yy, xx))
        if len(points) < 20:
            return {"valid": False}
        p = np.array(points)
        mask = np.ones(len(p), bool)
        for _ in range(3):
            ajustar_geometria = np.polyfit(p[mask, 0], p[mask, 1], 1)
            res = p[:, 1] - np.polyval(ajustar_geometria, p[:, 0])
            mask = np.abs(res) < max(0.25, 3 * np.median(np.abs(res)))
            if mask.sum() < 20:
                return {"valid": False}
        results.append(
            {
                "angle": float(np.degrees(np.arctan(ajustar_geometria[0]))),
                "residual": float(np.sqrt(np.mean(res[mask] ** 2))),
            }
        )
    spread = abs(results[0]["angle"] - results[1]["angle"])
    return {
        "valid": spread < 0.35 and max(r["residual"] for r in results) < 0.35,
        "angle": float(np.mean([r["angle"] for r in results])),
        "side_disagreement_deg": spread,
        "sides": results,
    }


def main():
    cap = cv2.VideoCapture(str(MOV))
    summaries = []
    for dest in sorted(DEST.glob("case_*")):
        if not dest.is_dir():
            continue
        rows = json.loads((dest / "measurements.json").read_text())
        out = []
        if (dest / "physical_rotation.json").exists():
            out = json.loads((dest / "physical_rotation.json").read_text())
        for r in [] if out else rows:
            source = previsualizacion(leer_analisis(ROOTS[0] / f"{r['source_frame']:05d}.dng"))
            cap.set(cv2.CAP_PROP_POS_FRAMES, r["mov_frame"])
            ok, bgr = cap.read()
            if not ok:
                raise RuntimeError("MOV decode")
            movie = cv2.cvtColor(cv2.resize(bgr, (1014, 760)), cv2.COLOR_BGR2GRAY)
            a = side_angle(source)
            b = side_angle(movie)
            out.append(
                {
                    "source_frame": r["source_frame"],
                    "source_sides": a,
                    "mov_sides": b,
                    "source_to_export": r["source_to_export"],
                }
            )
        dump(dest / "physical_rotation.json", out)
        common = [
            r
            for r in out
            if r["source_sides"]["valid"]
            and r["mov_sides"]["valid"]
            and r["source_to_export"]["valid"]
        ]
        stats = {"case": dest.name, "common": len(common)}
        if common:
            a = np.array([r["source_sides"]["angle"] for r in common])
            b = np.array([r["mov_sides"]["angle"] for r in common])
            applied = np.array([r["source_to_export"]["angle_source_to_mov_deg"] for r in common])
            stats.update(
                source_angle_std_deg=float(a.std()),
                mov_angle_std_deg=float(b.std()),
                source_range_deg=float(np.ptp(a)),
                mov_range_deg=float(np.ptp(b)),
                consistency_error_deg=float(np.median(np.abs(b - a + applied))),
            )
        summaries.append(stats)
        fig, ax = plt.subplots(figsize=(11, 4))
        for name, label in [
            ("source_sides", "Original DNG / lados de perforación"),
            ("mov_sides", "Resolve / lados de perforación"),
        ]:
            ax.plot(
                [r["source_frame"] for r in out],
                [r[name]["angle"] if r[name]["valid"] else np.nan for r in out],
                label=label,
            )
        ax.set(
            xlabel="Fotograma DNG",
            ylabel="Inclinación respecto a vertical / °",
            title="Orientación física por ajuste subpíxel de ambos lados",
        )
        ax.legend()
        ax.grid(alpha=0.3)
        fig.tight_layout()
        fig.savefig(dest / "physical_rotation.png", dpi=140)
        plt.close(fig)
        print(stats, flush=True)
    cap.release()
    dump(DEST / "physical_rotation_summary.json", summaries)


if __name__ == "__main__":
    main()
