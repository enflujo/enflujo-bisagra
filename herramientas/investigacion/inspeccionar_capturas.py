"""Read-only DNG inventory and stratified diagnostic sampling."""

import hashlib
import json
import time
from collections import Counter
from pathlib import Path

import cv2
import numpy as np
import rawpy
import tifffile
from PIL import Image, ImageDraw

RAIZ = Path(__file__).resolve().parents[2]
ROOTS = [RAIZ / "datos_locales" / "captura_a", RAIZ / "datos_locales" / "captura_b"]
OUT = RAIZ / "results"


def dump(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False, default=str), encoding="utf-8")


def leer_analisis(path):
    # Average the two green CFA sites: no demosaicing, no color rendering.
    with rawpy.imread(str(path)) as r:
        a = r.raw_image_visible.astype(np.float32)
        pattern = r.raw_pattern
        if pattern is None or pattern.shape != (2, 2):
            raise ValueError(f"Unsupported CFA geometry: {path}")
        greens = [
            (y, x) for y in range(2) for x in range(2) if r.color_desc[pattern[y, x]] == ord("G")
        ]
        if len(greens) != 2 or a.shape[0] % 4 or a.shape[1] % 4:
            raise ValueError(f"Unsupported sampling geometry: {path}")
        planes = [(a[y::2, x::2] - r.black_level_per_channel[pattern[y, x]]) for y, x in greens]
        g = np.mean(planes, axis=0)
        g = np.clip(g / (r.white_level - np.mean(r.black_level_per_channel)), 0, 1)
        g = cv2.resize(g, (a.shape[1] // 4, a.shape[0] // 4), interpolation=cv2.INTER_AREA)
    return g.astype(np.float32)


def previsualizacion(g):
    return np.uint8(np.clip(g, 0, 1) ** (1 / 2.2) * 255)


def main():
    reports = []
    for root in ROOTS:
        files = sorted(p for p in root.rglob("*") if p.is_file())
        dng = [p for p in files if p.suffix.lower() == ".dng"]
        dest = OUT / root.name
        dest.mkdir(parents=True, exist_ok=True)
        ids = np.unique(np.linspace(0, len(dng) - 1, 24, dtype=int))
        rows = []
        sheet = Image.new("RGB", (4 * 350, 6 * 285), "#181818")
        draw = ImageDraw.Draw(sheet)
        for j, i in enumerate(ids):
            p = dng[i]
            start = time.perf_counter()
            with tifffile.TiffFile(p) as t:
                tags = {
                    x.name: x.value
                    for x in t.pages[0].tags.values()
                    if x.name not in ("StripOffsets", "StripByteCounts")
                }
            g = leer_analisis(p)
            im = Image.fromarray(previsualizacion(g)).convert("RGB")
            im.thumbnail((350, 260))
            sheet.paste(im, ((j % 4) * 350, (j // 4) * 285 + 25))
            draw.text(((j % 4) * 350 + 8, (j // 4) * 285 + 6), p.name, fill="white")
            np.save(dest / (p.stem + ".npy"), g)
            with p.open("rb") as source:
                huella_datos = hashlib.file_digest(source, "sha256").hexdigest()
            rows.append(
                {
                    "file": p.name,
                    "index": int(i),
                    "tags": tags,
                    "p01_p50_p99": np.percentile(g, [1, 50, 99]).tolist(),
                    "saturated_fraction": float(np.mean(g >= 0.999)),
                    "seconds": time.perf_counter() - start,
                    "sha256": huella_datos,
                }
            )
        sheet.save(dest / "contact_sheet.jpg", quality=92)
        numeric = [int(p.stem) for p in dng if p.stem.isdigit()]
        info = {
            "root": str(root),
            "files": len(files),
            "extensions": dict(Counter(p.suffix for p in files)),
            "total_bytes": sum(p.stat().st_size for p in files),
            "size_histogram": dict(Counter(p.stat().st_size for p in files)),
            "first": dng[0].name,
            "last": dng[-1].name,
            "missing_numbers": sorted(set(range(min(numeric), max(numeric) + 1)) - set(numeric)),
            "subdirectories": [str(p.relative_to(root)) for p in root.rglob("*") if p.is_dir()],
            "samples": rows,
        }
        dump(dest / "inventory.json", info)
        reports.append({k: v for k, v in info.items() if k != "samples"})
        print(root.name, len(dng), "sampled", len(rows), flush=True)
    dump(OUT / "inventory_summary.json", reports)


if __name__ == "__main__":
    main()
