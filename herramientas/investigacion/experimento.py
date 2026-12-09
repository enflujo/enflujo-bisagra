"""Bounded initial experimento: automatically select six 24-frame windows per scan."""

import argparse
import json
import os
import time
from pathlib import Path

import cv2
import numpy as np

os.environ.setdefault("MPLCONFIGDIR", str(Path(__file__).resolve().parents[2] / ".mpl-cache"))
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

from herramientas.investigacion.inspeccionar_capturas import (
    OUT,
    ROOTS,
    dump,
    leer_analisis,
    previsualizacion,
)
from herramientas.investigacion.registro import estimate, matrix_full, perforation, warp

PROFILE = json.loads((Path(__file__).with_name("profiles.json")).read_text())["super8_local"]
METHODS = ["contour", "physical_ecc", "content_phase", "hybrid"]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    summaries = []
    for root in ROOTS:
        folder = OUT / root.name
        inventario = json.loads((folder / "inventory.json").read_text(encoding="utf-8"))
        scout = []
        for s in inventario["samples"]:
            g = np.load(folder / (Path(s["file"]).stem + ".npy"))
            d = perforation(g, PROFILE)
            scout.append(
                {
                    "file": s["file"],
                    "index": s["index"],
                    "detection": d,
                    "brightness": float(np.median(g)),
                }
            )
        dump(folder / "scout.json", scout)
        valid = [s for s in scout if s["detection"]["valid"]]
        invalid = [s for s in scout if not s["detection"]["valid"]]
        chosen = [
            (valid[0], "early"),
            (valid[len(valid) // 2], "middle"),
            (max(valid, key=lambda s: s["detection"]["center"][1]), "vertical_extreme"),
            (max(valid, key=lambda s: s["brightness"]), "bright"),
        ]
        if invalid:
            chosen.append((invalid[0], "detection_failure"))
        chosen.extend((s, "additional_failure") for s in invalid[1:3])
        chosen.append((scout[-1], "end"))
        seen = set()
        for sample, reason in chosen:
            start = max(0, min(sample["index"] - 12, inventario["files"] - 24))
            if start in seen:
                continue
            seen.add(start)
            dest = folder / f"window_{start:05d}"
            dest.mkdir(exist_ok=True)
            if args.resume and (dest / "metrics.json").exists():
                summaries.append(json.loads((dest / "metrics.json").read_text()))
                continue
            frames = []
            source = []
            tick = time.perf_counter()
            for idx in range(start, start + 24):
                p = root / f"{idx:05d}.dng"
                g = leer_analisis(p)
                if g.shape != (760, 1014):
                    raise ValueError(f"Capture profile needs recalibration for {p}: {g.shape}")
                frames.append(g)
                source.append(
                    {"file": p.name, "bytes": p.stat().st_size, "mtime_ns": p.stat().st_mtime_ns}
                )
            io_seconds = time.perf_counter() - tick
            detections = [perforation(g, PROFILE) for g in frames]
            good = [j for j, d in enumerate(detections) if d["valid"]]
            reference = good[len(good) // 2] if good else 0
            ref = frames[reference]
            registros = []
            videos = {}
            for method in ["raw"] + METHODS:
                writer = cv2.VideoWriter(
                    str(dest / (method + ".mp4")),
                    cv2.VideoWriter_fourcc(*"mp4v"),
                    12,
                    (1014, 760),
                    False,
                )
                if not writer.isOpened():
                    raise RuntimeError("Preview video encoder unavailable")
                videos[method] = writer
            for j, g in enumerate(frames):
                tick = time.perf_counter()
                estimates, d = estimate(ref, g, PROFILE)
                row = {
                    "source": source[j],
                    "reference_file": source[reference]["file"],
                    "detection": d,
                    "estimation_seconds": time.perf_counter() - tick,
                    "methods": {},
                }
                videos["raw"].write(previsualizacion(g))
                for method, e in estimates.items():
                    e["matrix_source_to_reference_full_resolution"] = (
                        matrix_full(e["correction"]) if e["valid"] else None
                    )
                    out = warp(g, e["correction"]) if e["valid"] else g
                    videos[method].write(previsualizacion(out))
                    row["methods"][method] = e
                    if j in [0, 12, 23] and method == "hybrid":
                        before = cv2.cvtColor(previsualizacion(g), cv2.COLOR_GRAY2BGR)
                        if d["valid"]:
                            x, y, w, h = d["bbox"]
                            cv2.rectangle(before, (x, y), (x + w, y + h), (0, 255, 0), 2)
                        label = "accepted" if e["valid"] else "REVIEW: uncorrected"
                        cv2.putText(
                            before,
                            label,
                            (230, 35),
                            cv2.FONT_HERSHEY_SIMPLEX,
                            0.8,
                            (0, 255, 255),
                            2,
                        )
                        cv2.imwrite(
                            str(dest / f"diagnostic_{j:02d}.jpg"),
                            np.hstack(
                                [before, cv2.cvtColor(previsualizacion(out), cv2.COLOR_GRAY2BGR)]
                            ),
                        )
                registros.append(row)
            for writer in videos.values():
                writer.release()
            # Compare ONLY on the same valid frames. Contour residual is an internal
            # consistency measure, never independent ground truth for the contour method.
            common = [
                j
                for j, r in enumerate(registros)
                if r["detection"]["valid"] and all(e["valid"] for e in r["methods"].values())
            ]
            metrics = {
                "scan": root.name,
                "start": start,
                "selection_reason": reason,
                "reference": source[reference]["file"],
                "frames": len(frames),
                "common_valid_frames": len(common),
                "read_seconds": io_seconds,
                "estimate_seconds": sum(r["estimation_seconds"] for r in registros),
                "methods": {},
            }
            if len(common) > 1:
                pos = np.array([registros[j]["detection"]["center"] for j in common]) * 4
                metrics["raw_perforation_rms_px"] = float(
                    np.sqrt(np.mean(np.sum((pos - pos.mean(0)) ** 2, axis=1)))
                )
            fig, axes = plt.subplots(2, 1, figsize=(10, 6), sharex=True)
            for method in METHODS:
                accepted = sum(r["methods"][method]["valid"] for r in registros)
                m = {"accepted": accepted, "rejected": len(registros) - accepted}
                if len(common) > 1:
                    shifts = (
                        np.array([registros[j]["methods"][method]["correction"] for j in common])
                        * 4
                    )
                    residual = pos + shifts
                    m["perforation_rms_px_internal"] = float(
                        np.sqrt(np.mean(np.sum((residual - residual.mean(0)) ** 2, axis=1)))
                    )
                metrics["methods"][method] = m
                xy = (
                    np.array(
                        [
                            r["methods"][method].get("correction", [np.nan, np.nan])
                            if r["methods"][method]["valid"]
                            else [np.nan, np.nan]
                            for r in registros
                        ]
                    )
                    * 4
                )
                for k in range(2):
                    axes[k].plot(range(start, start + 24), xy[:, k], label=method)
            axes[0].set_ylabel("Corrección X / píxeles originales")
            axes[1].set_ylabel("Corrección Y / píxeles originales")
            axes[1].set_xlabel("Fotograma")
            axes[0].legend(ncol=2)
            fig.suptitle(root.name + " — " + reason)
            fig.tight_layout()
            fig.savefig(dest / "trajectories.png", dpi=130)
            plt.close(fig)
            dump(
                dest / "transforms.json",
                {
                    "schema_version": 1,
                    "coordinate_convention": "source_to_reference; x right; y down; full sensor pixels; no crop; translation only",
                    "source_dimensions": [4056, 3040],
                    "analysis_dimensions": [1014, 760],
                    "profile": PROFILE,
                    "preview": "green CFA mean; gamma 1/2.2; 8-bit; 12 fps for inspection only; invalid estimates shown uncorrected",
                    "registros": registros,
                },
            )
            dump(dest / "metrics.json", metrics)
            summaries.append(metrics)
            manifest = json.loads((dest / "transforms.json").read_text(encoding="utf-8"))
            manifest["source_root"] = str(root)
            dump(dest / "transforms.json", manifest)
            print(root.name, start, reason, metrics["methods"], flush=True)
    dump(OUT / "experiment_summary.json", summaries)


if __name__ == "__main__":
    main()
