"""Resumen de calidad, segmentación y lámina de revisión de un análisis."""

import json
from collections import Counter
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw

from .entrada_salida import destino_seguro, guardar_json_atomico, leer_analisis
from .proceso import registros


def informe(analisis, salida):
    """Crea summary.json y una lámina de muestras en una carpeta nueva.

    Resume aceptados, pendientes, avisos y segmentos. Selecciona hasta
    seis ejemplos de cada grupo y devuelve el resumen escrito. El destino
    debe estar fuera de los originales.
    """
    analisis = Path(analisis)
    especificacion = json.loads((analisis / "run.json").read_text(encoding="utf-8"))
    raiz = Path(especificacion["source_root"])
    salida = destino_seguro(salida, raiz)
    if salida.exists():
        raise FileExistsError("El informe de revisión requiere un destino nuevo")
    filas = list(registros(analisis))
    aceptados = [r for r in filas if r["status"] == "accepted"]
    revision = [r for r in filas if r["status"] != "accepted"]
    motivos = Counter(r["reason"] for r in revision)
    avisos = Counter(w for r in filas for w in r["warnings"])
    resumen = {
        "processed": len(filas),
        "accepted": len(aceptados),
        "review": len(revision),
        "review_reasons": dict(motivos),
        "warnings": dict(avisos),
        "review_frames": [r["source"]["name"] for r in revision],
    }
    from .perfiles import PREDETERMINADOS
    from .segmentacion import segmentar_registros

    resumen["segmentation"] = segmentar_registros(
        filas,
        {**PREDETERMINADOS, **especificacion["calibration"]["profile"]["settings"]},
        especificacion["selection"]["step"],
    )
    seleccionados = []
    for grupo in [revision, aceptados]:
        seleccionados.extend(
            grupo[i]
            for i in np.unique(np.linspace(0, len(grupo) - 1, min(6, len(grupo)), dtype=int))
            if len(grupo)
        )
    salida.mkdir(parents=True)
    guardar_json_atomico(salida / "summary.json", resumen)
    if seleccionados:
        lamina = Image.new("RGB", (1200, 330 * ((len(seleccionados) + 2) // 3)), "#171717")
        dibujo = ImageDraw.Draw(lamina)
        for j, r in enumerate(seleccionados):
            g, metadatos = leer_analisis(
                raiz / r["source"]["name"],
                especificacion["calibration"]["profile"]["settings"]["max_width"],
                especificacion["calibration"]["profile"].get("preparacion_imagen"),
            )
            imagen = cv2.cvtColor(np.uint8(g ** (1 / 2.2) * 255), cv2.COLOR_GRAY2BGR)
            for obs, ancla in zip(r.get("anchors", []), especificacion["calibration"]["anchors"]):
                if obs.get("current_center"):
                    centro = np.array(obs["current_center"])
                    ref = np.array(ancla["center"])
                    x, y, w, h = ancla["box"]
                    posicion = np.array([x, y]) + centro - ref
                    cv2.rectangle(
                        imagen,
                        tuple(posicion.astype(int)),
                        tuple((posicion + [w, h]).astype(int)),
                        (0, 255, 0) if obs["valid"] else (0, 0, 255),
                        2,
                    )
            im = Image.fromarray(cv2.cvtColor(imagen, cv2.COLOR_BGR2RGB))
            im.thumbnail((400, 290))
            x = j % 3 * 400
            y = j // 3 * 330
            lamina.paste(im, (x, y + 40))
            dibujo.text((x + 8, y + 6), r["source"]["name"] + " / " + r["status"], fill="white")
            dibujo.text((x + 8, y + 22), r.get("reason", "")[:48], fill="#aaaaaa")
        lamina.save(salida / "review.jpg", quality=92)
    return resumen
