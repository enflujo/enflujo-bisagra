"""Calibración de perforaciones cortadas por dos bordes adyacentes del sensor.

Se conserva únicamente el soporte medido. Los lados, el centro y el tamaño
ausentes nunca se reconstruyen desde dimensiones nominales de película.
"""

import cv2
import numpy as np

from .detectores import lados_recortados, region_pixeles


def calibrar_esquina_sensor(g, ancla):
    """Calibra la esquina visible de una perforación cortada por dos lados.

    Recibe luminancia de polaridad clara y un ancla con roi. Devuelve el
    ancla y la plantilla; rechaza lados opuestos, geometría ambigua o falta
    de soporte visible. Excluye los límites fijos del sensor.
    """
    x0, y0, x1, y1 = region_pixeles(ancla["roi"], g.shape)
    roi = g[y0:y1, x0:x1]
    lo, hi = np.percentile(roi, [5, 99.8])
    grupos = []
    H, W = g.shape
    if hi - lo < 0.05:
        raise ValueError(f"{ancla['id']}: contraste físico insuficiente")
    for nivel in (0.35, 0.5, 0.65, 0.7, 0.75, 0.8, 0.85):
        contornos, _ = cv2.findContours(
            np.uint8(roi > lo + nivel * (hi - lo)) * 255, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE
        )
        for c in contornos:
            x, y, w, h = cv2.boundingRect(c)
            X = x + x0
            Y = y + y0
            lados = lados_recortados(X, Y, w, h, g.shape)
            if (
                len(lados) != 2
                or {"left", "right"} <= set(lados)
                or {"top", "bottom"} <= set(lados)
            ):
                continue
            if (
                min(w, h) < 16
                or not 0.2 < w / h < 5
                or cv2.contourArea(c) < 0.75 * w * h
                or w * h > 0.6 * roi.size
            ):
                continue
            if (
                ("left" not in lados and x < 3)
                or ("top" not in lados and y < 3)
                or ("right" not in lados and x + w > roi.shape[1] - 3)
                or ("bottom" not in lados and y + h > roi.shape[0] - 3)
            ):
                continue
            margen = max(6, round(min(w, h) * 0.08))
            tx = max(x0, X - margen, 3)
            ty = max(y0, Y - margen, 3)
            ex = min(x1, X + w + margen, W - 3)
            ey = min(y1, Y + h + margen, H - 3)
            if "left" in lados:
                tx = max(tx, X + margen, X + round(w * 0.4))
            if "right" in lados:
                ex = min(ex, X + w - margen, X + round(w * 0.6))
            if "top" in lados:
                ty = max(ty, Y + margen, Y + round(h * 0.4))
            if "bottom" in lados:
                ey = min(ey, Y + h - margen, Y + round(h * 0.6))
            if min(ex - tx, ey - ty) < 24:
                continue
            interior = g[Y + margen : Y + h - margen, X + margen : X + w - margen]
            exteriores = []
            if "left" not in lados:
                exteriores.append(g[Y + margen : Y + h - margen, tx:X])
            if "right" not in lados:
                exteriores.append(g[Y + margen : Y + h - margen, X + w : ex])
            if "top" not in lados:
                exteriores.append(g[ty:Y, X + margen : X + w - margen])
            if "bottom" not in lados:
                exteriores.append(g[Y + h : ey, X + margen : X + w - margen])
            if not interior.size or any(
                not e.size or np.median(interior) - np.median(e) < 0.04 for e in exteriores
            ):
                continue
            centro = np.array([X + w / 2, Y + h / 2])
            clave = tuple(lados)
            grupo = next(
                (
                    p
                    for p in grupos
                    if p[0]["sides"] == clave
                    and np.linalg.norm(p[0]["center"] - centro) < 0.15 * min(w, h)
                ),
                None,
            )
            dato = {
                "sides": clave,
                "center": centro,
                "box": [tx, ty, ex, ey],
                "visible_box": [X, Y, w, h],
                "level": nivel,
            }
            if grupo is None:
                grupos.append([dato])
            else:
                grupo.append(dato)
    grupos = [p for p in grupos if len({e["level"] for e in p}) >= 3]
    if len(grupos) != 1:
        raise ValueError(
            f"{ancla['id']}: no hay una esquina física inequívoca que observe ambos ejes"
        )
    grupo = grupos[0]
    lados = list(grupo[0]["sides"])
    tx, ty, ex, ey = np.median([e["box"] for e in grupo], axis=0).astype(int)
    esquina = ("b" if "top" in lados else "t") + ("r" if "left" in lados else "l")
    plantilla = g[ty:ey, tx:ex].copy()
    h, w = plantilla.shape
    cw = max(12, round(w * 0.42))
    ch = max(12, round(h * 0.42))
    ox = 0 if esquina[1] == "l" else w - cw
    oy = 0 if esquina[0] == "t" else h - ch
    parte = plantilla[oy : oy + ch, ox : ox + cw]
    dx = cv2.Sobel(parte, cv2.CV_32F, 1, 0)
    dy = cv2.Sobel(parte, cv2.CV_32F, 0, 1)
    valores = np.linalg.eigvalsh(
        [[np.mean(dx * dx), np.mean(dx * dy)], [np.mean(dx * dy), np.mean(dy * dy)]]
    )
    if parte.std() < 0.015 or valores[0] < 0.01 * valores[1]:
        raise ValueError(f"{ancla['id']}: la esquina visible no observa ambos ejes")
    visible = np.median([e["visible_box"] for e in grupo], axis=0).astype(int).tolist()
    # Conservar la esquina compacta comprobada como semilla independiente. La
    # plantilla abarca todo el contorno físico visible con un margen fijo de
    # exclusión del sensor. Una máscara selecciona los píxeles del contorno.
    seed = [int(tx), int(ty), int(ex - tx), int(ey - ty)]
    X, Y, vw, vh = visible
    margen = max(6, round(min(vw, vh) * 0.08))
    tx = max(x0, X - margen, 8)
    ty = max(y0, Y - margen, 8)
    ex = min(x1, X + vw + margen, W - 8)
    ey = min(y1, Y + vh + margen, H - 8)
    extension = {}
    if tx <= seed[0] and ty <= seed[1] and ex >= seed[0] + seed[2] and ey >= seed[1] + seed[3]:
        extension = {"seed_box": seed, "contour_refinement_schema": 1}
    else:
        tx, ty, sw, sh = seed
        ex = tx + sw
        ey = ty + sh
    plantilla = g[ty:ey, tx:ex].copy()
    return {
        **ancla,
        "box": [int(tx), int(ty), int(ex - tx), int(ey - ty)],
        "center": [float((tx + ex) / 2), float((ty + ey) / 2)],
        **extension,
        "hole_size": visible[2:],
        "visible_hole_box": visible,
        "partial_calibration": True,
        "clipped_side": None,
        "clipped_sides": lados,
        "visible_corners": [esquina],
        "measurement_geometry": "physical_corner_at_sensor_corner",
        "observed_axes": ["x", "y"],
        "corner_gradient_ratio": float(valores[0] / valores[1]),
    }, plantilla
