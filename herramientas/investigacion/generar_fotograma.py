"""Explicit opt-in diagnostic RGB16 PNG render; not a preservation RAW or agreed master."""

import argparse
import json
from pathlib import Path

import cv2
import numpy as np
import rawpy


def representacion(source, matrix, output):
    source = Path(source).resolve()
    output = Path(output).resolve()
    proyecto = Path(__file__).resolve().parents[2]
    if not output.is_relative_to(proyecto) or output == source:
        raise ValueError("Diagnostic output must remain inside the experimento project")
    if output.exists():
        raise FileExistsError(output)
    if output.suffix.lower() != ".png":
        raise ValueError("This diagnostic adapter only supports explicitly selected PNG16")
    m = np.asarray(matrix, dtype=np.float64)
    if m.shape != (3, 3) or not np.all(np.isfinite(m)) or not np.allclose(m[2], [0, 0, 1]):
        raise ValueError("Invalid affine matrix")
    # Subpixel warps on an undemosaiced CFA would mix color sites incorrectly.
    with rawpy.imread(str(source)) as raw:
        rgb = raw.postprocess(
            output_bps=16,
            gamma=(1, 1),
            no_auto_bright=True,
            use_camera_wb=True,
            output_color=rawpy.ColorSpace.sRGB,
            user_flip=0,
        )
    dst = cv2.warpAffine(
        rgb,
        m[:2],
        (rgb.shape[1], rgb.shape[0]),
        flags=cv2.INTER_LANCZOS4,
        borderMode=cv2.BORDER_CONSTANT,
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    if not cv2.imwrite(str(output), cv2.cvtColor(dst, cv2.COLOR_RGB2BGR)):
        raise IOError("PNG write failed")
    check = cv2.imread(str(output), cv2.IMREAD_UNCHANGED)
    if check.dtype != np.uint16 or check.shape != rgb.shape:
        raise RuntimeError("Render verification failed")
    output.with_suffix(".json").write_text(
        json.dumps(
            {
                "source": str(source),
                "matrix": m.tolist(),
                "dtype": str(check.dtype),
                "shape": list(check.shape),
                "render": "LibRaw camera white balance, linear sRGB primaries, gamma 1, no auto brightness; PNG without embedded color profile; diagnostic only; original RAW retained",
                "interpolation": "single Lanczos4 geometric resampling after demosaic",
                "border": "black; no crop",
            },
            indent=2,
        ),
        encoding="utf-8",
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--source", required=True)
    p.add_argument("--transforms", required=True)
    p.add_argument("--output", required=True)
    a = p.parse_args()
    data = json.loads(Path(a.transforms).read_text(encoding="utf-8"))
    if Path(data["source_root"]).resolve() != Path(a.source).resolve().parent:
        raise ValueError("Source sequence mismatch")
    row = next(r for r in data["registros"] if r["source"]["file"] == Path(a.source).name)
    stat = Path(a.source).stat()
    if stat.st_size != row["source"]["bytes"] or stat.st_mtime_ns != row["source"]["mtime_ns"]:
        raise ValueError("Source changed since estimation")
    matrix = row["methods"]["hybrid"]["matrix_source_to_reference_full_resolution"]
    if matrix is None:
        raise ValueError("Rejected estimate; manual review required")
    representacion(a.source, matrix, a.output)
