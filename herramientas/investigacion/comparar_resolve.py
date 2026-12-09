"""Sparse perforation angle survey and direct source/export feature registro."""

import os
import time
from pathlib import Path

os.environ.setdefault("MPLCONFIGDIR", str(Path(__file__).resolve().parents[2] / ".mpl-cache"))
import cv2
import matplotlib
import numpy as np

matplotlib.use("Agg")
import matplotlib.pyplot as plt

from herramientas.investigacion.inspeccionar_capturas import (
    dump,
)
from herramientas.investigacion.inspeccionar_resolve import DEST, MOV


def hole(g):
    h, w = g.shape
    crop = g[:, : int(w * 0.23)]
    observations = []
    for th in (170, 200, 230):
        contours, _ = cv2.findContours(
            np.uint8(crop > th) * 255, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE
        )
        found = []
        for c in contours:
            x, y, bw, bh = cv2.boundingRect(c)
            if x <= 1 or y <= 1 or x + bw >= crop.shape[1] - 1 or y + bh >= h - 1:
                continue
            if not (0.07 * w < bw < 0.18 * w and 0.13 * h < bh < 0.29 * h):
                continue
            if cv2.contourArea(c) / (bw * bh) < 0.78:
                continue
            box = cv2.boxPoints(cv2.minAreaRect(c))
            bordes = np.roll(box, -1, axis=0) - box
            v = bordes[np.argmax(np.linalg.norm(bordes, axis=1))]
            if v[1] < 0:
                v = -v
            angle = float(np.degrees(np.arctan2(v[0], v[1])))
            found.append(
                {"angle": angle, "center": [x + bw / 2, y + bh / 2], "bbox": [x, y, bw, bh]}
            )
        if len(found) == 1:
            observations.append(found[0])
    if len(observations) < 2:
        return {"valid": False}
    angles = np.array([o["angle"] for o in observations])
    spread = float(np.ptp(angles))
    o = observations[len(observations) // 2]
    o.update(valid=spread < 0.7, angle=float(np.median(angles)), threshold_angle_range=spread)
    return o


SIFT = cv2.SIFT_create(nfeatures=1800)


def features(g):
    mask = np.zeros(g.shape, np.uint8)
    h, w = g.shape
    mask[int(0.18 * h) : int(0.83 * h), int(0.24 * w) : int(0.92 * w)] = 255
    return SIFT.detectAndCompute(cv2.createCLAHE(2, (8, 8)).apply(g), mask)


def match(a, b):
    ka, da = features(a)
    kb, db = features(b)
    if da is None or db is None:
        return {"valid": False, "inliers": 0}
    pairs = cv2.BFMatcher().knnMatch(da, db, k=2)
    good = [p[0] for p in pairs if len(p) == 2 and p[0].distance < 0.7 * p[1].distance]
    if len(good) < 10:
        return {"valid": False, "inliers": 0}
    p = np.float32([ka[m.queryIdx].pt for m in good])
    q = np.float32([kb[m.trainIdx].pt for m in good])
    M, mask = cv2.estimateAffinePartial2D(
        p, q, method=cv2.RANSAC, ransacReprojThreshold=2, maxIters=3000
    )
    if M is None:
        return {"valid": False, "inliers": 0}
    mask = mask.ravel().astype(bool)
    err = np.linalg.norm(p @ M[:, :2].T + M[:, 2] - q, axis=1)
    angle = float(np.degrees(np.arctan2(M[1, 0], M[0, 0])))
    scale = float(np.hypot(M[0, 0], M[1, 0]))
    return {
        "valid": bool(int(mask.sum()) >= 20 and np.median(err[mask]) < 1.5),
        "inliers": int(mask.sum()),
        "matches": len(good),
        "angle_source_to_mov_deg": angle,
        "scale": scale,
        "median_error_analysis_px": float(np.median(err[mask])),
        "matrix": M.tolist(),
    }


def main():
    cap = cv2.VideoCapture(str(MOV))
    rows = []
    started = time.perf_counter()
    for n in range(0, 26640, 72):
        cap.set(cv2.CAP_PROP_POS_FRAMES, n)
        ok, bgr = cap.read()
        if not ok:
            raise RuntimeError(f"Decode failed: {n}")
        g = cv2.cvtColor(cv2.resize(bgr, (1014, 760)), cv2.COLOR_BGR2GRAY)
        rows.append({"mov_frame": n, "seconds": n / 24, "hole": hole(g)})
        if len(rows) % 50 == 0:
            print("survey", len(rows), flush=True)
    cap.release()
    dump(
        DEST / "rotation_survey.json",
        {"step_seconds": 3, "seconds_elapsed": time.perf_counter() - started, "rows": rows},
    )
    valid = [r for r in rows if r["hole"]["valid"]]
    fig, ax = plt.subplots(figsize=(12, 4))
    ax.plot([r["seconds"] / 60 for r in valid], [r["hole"]["angle"] for r in valid], ".-", lw=0.6)
    ax.set(
        xlabel="Minutos del MOV",
        ylabel="Inclinación de perforación / grados",
        title="Muestreo cada 3 segundos; inclinación respecto a la vertical",
    )
    ax.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(DEST / "rotation_survey.png", dpi=140)
    plt.close(fig)
    extremes = sorted(valid, key=lambda r: abs(r["hole"]["angle"]), reverse=True)
    selected = []
    for r in extremes:
        if all(abs(r["seconds"] - s["seconds"]) > 25 for s in selected):
            selected.append(r)
        if len(selected) == 4:
            break
    # Include a low-angle control, separated from extreme cases.
    stable = min([r for r in valid if r["seconds"] > 40], key=lambda r: abs(r["hole"]["angle"]))
    selected.append(stable)
    dump(DEST / "selected_cases.json", selected)
    print("selected", [(r["seconds"], r["hole"]["angle"]) for r in selected], flush=True)


if __name__ == "__main__":
    main()
