"""Wide-field scene rotation diagnostic; preserves distinction from physical truth."""

import json
import os
from pathlib import Path

os.environ.setdefault("MPLCONFIGDIR", str(Path(__file__).resolve().parents[2] / ".mpl-cache"))
import matplotlib
import numpy as np

matplotlib.use("Agg")
import matplotlib.pyplot as plt

from herramientas.investigacion.comparar_resolve import match
from herramientas.investigacion.inspeccionar_capturas import (
    ROOTS,
    dump,
    leer_analisis,
    previsualizacion,
)
from herramientas.investigacion.inspeccionar_resolve import DEST


def main():
    summaries = []
    for dest in sorted(DEST.glob("case_*")):
        if not dest.is_dir():
            continue
        rows = json.loads((dest / "measurements.json").read_text())
        ref = previsualizacion(leer_analisis(ROOTS[0] / f"{rows[18]['source_frame']:05d}.dng"))
        out = []
        if (dest / "scene_rotation.json").exists():
            out = json.loads((dest / "scene_rotation.json").read_text())
        for row in [] if out else rows:
            g = previsualizacion(leer_analisis(ROOTS[0] / f"{row['source_frame']:05d}.dng"))
            r = match(ref, g)
            a = row["source_to_export"]
            out.append(
                {
                    "source_frame": row["source_frame"],
                    "raw_match": r,
                    "export_rotation": r["angle_source_to_mov_deg"] + a["angle_source_to_mov_deg"]
                    if r["valid"] and a["valid"]
                    else None,
                }
            )
        dump(dest / "scene_rotation.json", out)
        common = [r for r in out if r["export_rotation"] is not None]
        a = np.array([r["raw_match"]["angle_source_to_mov_deg"] for r in common])
        b = np.array([r["export_rotation"] for r in common])
        stats = {
            "case": dest.name,
            "common": len(common),
            "raw_scene_angle_std": float(a.std()),
            "resolve_scene_angle_std": float(b.std()),
            "raw_scene_range": float(np.ptp(a)),
            "resolve_scene_range": float(np.ptp(b)),
        }
        valid_pairs = [
            (u, v)
            for u, v in zip(out, out[1:])
            if u["export_rotation"] is not None and v["export_rotation"] is not None
        ]
        stats["raw_step_rms"] = float(
            np.sqrt(
                np.mean(
                    [
                        (
                            v["raw_match"]["angle_source_to_mov_deg"]
                            - u["raw_match"]["angle_source_to_mov_deg"]
                        )
                        ** 2
                        for u, v in valid_pairs
                    ]
                )
            )
        )
        stats["resolve_step_rms"] = float(
            np.sqrt(
                np.mean(
                    [(v["export_rotation"] - u["export_rotation"]) ** 2 for u, v in valid_pairs]
                )
            )
        )
        summaries.append(stats)
        fig, ax = plt.subplots(figsize=(11, 4))
        x = [r["source_frame"] for r in common]
        ax.plot(x, a - np.median(a), label="Original DNG / también prototipo de solo traslación")
        ax.plot(x, b - np.median(b), label="Resolve", color="crimson")
        ax.set(
            xlabel="Fotograma DNG",
            ylabel="Rotación de escena centrada / grados",
            title="Diagnóstico de escena: registro robusto de una región amplia",
        )
        ax.legend()
        ax.grid(alpha=0.3)
        fig.tight_layout()
        fig.savefig(dest / "scene_rotation.png", dpi=140)
        plt.close(fig)
        print(stats, flush=True)
    dump(DEST / "scene_rotation_summary.json", summaries)


if __name__ == "__main__":
    main()
