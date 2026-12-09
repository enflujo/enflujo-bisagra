"""Read-only MOV inspection and sparse diagnostic frames."""

import json
import subprocess

import numpy as np
from PIL import Image, ImageDraw

from herramientas.investigacion.inspeccionar_capturas import RAIZ, dump

MOV = RAIZ / "datos_locales" / "referencia.mov"
DEST = RAIZ / "results" / "resolve_comparison"


def frame(time, width=1014, height=760):
    ejecutar_comando = [
        "ffmpeg",
        "-v",
        "error",
        "-ss",
        str(time),
        "-i",
        str(MOV),
        "-frames:v",
        "1",
        "-vf",
        f"scale={width}:{height}",
        "-pix_fmt",
        "gray",
        "-f",
        "rawvideo",
        "pipe:1",
    ]
    r = subprocess.run(ejecutar_comando, capture_output=True, check=True)
    if len(r.stdout) != width * height:
        raise ValueError(f"No frame at {time}")
    return np.frombuffer(r.stdout, np.uint8).reshape(height, width).copy()


def main():
    DEST.mkdir(parents=True, exist_ok=True)
    probe = json.loads(
        subprocess.check_output(
            ["ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", str(MOV)]
        )
    )
    dump(DEST / "metadata.json", probe)
    times = np.linspace(0, 1108, 32)
    sheet = Image.new("RGB", (1400, 8 * 285), "#181818")
    draw = ImageDraw.Draw(sheet)
    for j, t in enumerate(times):
        g = frame(float(t))
        np.save(DEST / f"scout_{j:02d}.npy", g)
        im = Image.fromarray(g).convert("RGB")
        im.thumbnail((350, 260))
        sheet.paste(im, (j % 4 * 350, j // 4 * 285 + 25))
        draw.text(
            (j % 4 * 350 + 8, j // 4 * 285 + 6),
            f"{int(t) // 60:02d}:{t % 60:05.2f}  frame~{round(t * 24)}",
            fill="white",
        )
    sheet.save(DEST / "contact_sheet.jpg", quality=90)
    dump(DEST / "scout_times.json", times.tolist())
    print("32 MOV samples complete", flush=True)


if __name__ == "__main__":
    main()
