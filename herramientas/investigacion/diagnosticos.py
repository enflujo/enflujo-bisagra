"""Review clips, physical-only cohort metrics, overlays and immutable-source checks."""

import hashlib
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
    OUT,
    ROOTS,
    dump,
    leer_analisis,
)
from herramientas.investigacion.registro import warp


def main():
    summary = []
    verified = 0
    for root in ROOTS:
        folder = OUT / root.name
        inventario = json.loads((folder / "inventory.json").read_text(encoding="utf-8"))
        for s in inventario["samples"]:
            with (root / s["file"]).open("rb") as f:
                huella_datos = hashlib.file_digest(f, "sha256").hexdigest()
            if huella_datos != s["sha256"]:
                raise RuntimeError("Source changed: " + s["file"])
            verified += 1
        for dest in sorted(folder.glob("window_*")):
            if not (dest / "transforms.json").exists():
                continue
            data = json.loads((dest / "transforms.json").read_text(encoding="utf-8"))
            rows = data["registros"]
            data["source_root"] = str(root)
            dump(dest / "transforms.json", data)
            good = [r for r in rows if r["methods"]["hybrid"]["valid"]]
            m = {
                "scan": root.name,
                "window": dest.name,
                "accepted": len(good),
                "review": len(rows) - len(good),
            }
            if len(good) > 1:
                pts = np.array([r["detection"]["center"] for r in good]) * 4
                shifts = np.array([r["methods"]["hybrid"]["correction"] for r in good]) * 4
                m["raw_rms_px"] = float(np.sqrt(np.mean(np.sum((pts - pts.mean(0)) ** 2, axis=1))))
                res = pts + shifts
                m["corrected_rms_px_internal"] = float(
                    np.sqrt(np.mean(np.sum((res - res.mean(0)) ** 2, axis=1)))
                )
            summary.append(m)
            rawcap = cv2.VideoCapture(str(dest / "raw.mp4"))
            stabcap = cv2.VideoCapture(str(dest / "hybrid.mp4"))
            writer = cv2.VideoWriter(
                str(dest / "comparison.mp4"), cv2.VideoWriter_fourcc(*"mp4v"), 12, (1520, 610)
            )
            for r in rows:
                ok, a = rawcap.read()
                ok2, b = stabcap.read()
                if not ok or not ok2:
                    raise RuntimeError("Short preview")
                a = cv2.resize(a, (760, 570))
                b = cv2.resize(b, (760, 570))
                canvas = np.zeros((610, 1520, 3), np.uint8)
                canvas[40:, :760] = a
                canvas[40:, 760:] = b
                cv2.putText(
                    canvas,
                    "ORIGINAL " + r["source"]["file"],
                    (15, 28),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.7,
                    (255, 255, 255),
                    1,
                )
                status = (
                    "CORREGIDO" if r["methods"]["hybrid"]["valid"] else "REVISAR: SIN CORRECCION"
                )
                cv2.putText(
                    canvas, status, (775, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 255), 1
                )
                writer.write(canvas)
            writer.release()
            rawcap.release()
            stabcap.release()
            if len(good) > 1:
                refname = good[0]["reference_file"]
                ref = leer_analisis(root / refname)
                r = max(good, key=lambda r: np.linalg.norm(r["methods"]["hybrid"]["correction"]))
                cur = leer_analisis(root / r["source"]["file"])
                corrected = warp(cur, r["methods"]["hybrid"]["correction"])
                x, y, w, h = next(t for t in rows if t["source"]["file"] == refname)["detection"][
                    "bbox"
                ]
                sl = (
                    slice(max(0, y - 60), min(760, y + h + 60)),
                    slice(max(0, x - 50), min(1014, x + w + 50)),
                )
                fig, axes = plt.subplots(1, 4, figsize=(12, 4))
                for ax, img, title in zip(
                    axes,
                    [
                        np.stack([ref, cur, cur], -1)[sl],
                        np.stack([ref, corrected, corrected], -1)[sl],
                        np.abs(ref - cur)[sl],
                        np.abs(ref - corrected)[sl],
                    ],
                    [
                        "Superposición antes",
                        "Superposición después",
                        "Diferencia antes",
                        "Diferencia después",
                    ],
                ):
                    ax.imshow(img, vmin=0, vmax=1, cmap="magma")
                    ax.set_title(title)
                    ax.axis("off")
                fig.suptitle(root.name + " / " + r["source"]["file"] + " / referencia " + refname)
                fig.tight_layout()
                fig.savefig(dest / "overlay_difference.png", dpi=120)
                plt.close(fig)
    dump(OUT / "physical_cohort_metrics.json", summary)
    dump(
        OUT / "source_verification.json",
        {
            "sampled_sha256_unchanged": verified,
            "scope": "48 stratified source files; other originals only read by program; not an exhaustive hash audit",
        },
    )
    print(
        json.dumps(
            {
                "windows": len(summary),
                "frames": sum(s["accepted"] + s["review"] for s in summary),
                "accepted": sum(s["accepted"] for s in summary),
                "review": sum(s["review"] for s in summary),
                "hashes_verified": verified,
            }
        )
    )


if __name__ == "__main__":
    main()
