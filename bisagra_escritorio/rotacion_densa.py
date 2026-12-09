"""Orientación física densa y enlaces entre perforaciones de capturas vecinas.

Los desplazamientos de cada hueco son variables locales: su posición relativa
no fuerza el giro. La fusión temporal sigue incrementos medidos, sin imponer
que el ángulo o su velocidad deban ser suaves.
"""

from dataclasses import dataclass

import cv2
import numpy as np

from bisagra.detectores import lados_ancla


@dataclass(frozen=True)
class Configuracion:
    """Umbrales inmutables del ensayo de orientación física y enlaces entre perforaciones."""

    puntuacion_minima: float = 0.88
    ida_vuelta_max_px: float = 0.8
    giro_max_grados: float = 2.0
    pixeles_minimos: int = 200
    bandas: tuple = (5, 9, 13)
    informacion_minima: float = 1e-4
    enlace_puntuacion_minima: float = 0.96
    enlace_ida_vuelta_max_px: float = 0.25
    margen_direccion: float = 0.01
    enlaces_minimos: int = 3
    variacion_forma_grados: float = 0.15
    precision_enlace_grados: float = 0.03


def desplazamiento_observado(observacion):
    """Obtiene la traslación medida del centro o de las partes válidas de un ancla."""
    if observacion.get("valid"):
        return np.asarray(observacion["current_center"]) - observacion["reference_center"]
    partes = [
        p["displacement"]
        for p in observacion.get("landmarks", [])
        if p.get("valid") and "displacement" in p
    ]
    return np.median(partes, axis=0) if partes else None


def trasladar_ancla(ancla, delta):
    """Copia el ancla desplazando las cajas presentes y su centro, sin inventar campos."""
    copia = {**ancla}
    for clave in ("box", "visible_hole_box"):
        if clave not in ancla:
            continue
        copia[clave] = [
            float(ancla[clave][0] + delta[0]),
            float(ancla[clave][1] + delta[1]),
            *ancla[clave][2:],
        ]
    copia["center"] = (np.asarray(ancla["center"]) + delta).tolist()
    return copia


def mascara_borde(imagen, ancla, delta, banda=9):
    """Selecciona el contorno físico visible excluyendo el sensor y los cortes de la zona."""
    H, W = imagen.shape
    x, y, w, h = ancla.get("visible_hole_box", ancla["box"])
    tx, ty, tw, th = ancla["box"]
    dx, dy = delta
    lados = lados_ancla(ancla)
    # Limitar el soporte a la parte visible calibrada. Canny recibe la imagen
    # completa para que el límite de esa parte no fabrique un borde.
    x0 = max(8, round(max(tx, x - 5) + dx))
    x1 = min(W - 8, round(min(tx + tw, x + w + 5) + dx))
    y0 = max(8, round(max(ty, y - 10) + dy))
    y1 = min(H - 8, round(min(ty + th, y + h + 10) + dy))
    if "left" in lados:
        x1 = min(W - 8, round(x + w + 5 + dx))
    if "right" in lados:
        x0 = max(8, round(x - 5 + dx))
    if "top" in lados:
        y1 = min(H - 8, round(y + h + 5 + dy))
    if "bottom" in lados:
        y0 = max(8, round(y - 5 + dy))
    region = np.zeros((H, W), np.uint8)
    if x1 <= x0 or y1 <= y0:
        return region
    region[y0:y1, x0:x1] = 255
    # La textura de cámara o iluminación dentro del hueco no pertenece a la película.
    # Usar solo la vecindad del perímetro físico esperado, excluyendo lados recortados.
    ys, xs = np.ogrid[:H, :W]
    ancho = max(10, 0.2 * min(w, h))
    perimetro = np.zeros((H, W), bool)
    if "left" not in lados:
        perimetro |= np.abs(xs - (x + dx)) <= ancho
    if "right" not in lados:
        perimetro |= np.abs(xs - (x + w + dx)) <= ancho
    if "top" not in lados:
        perimetro |= np.abs(ys - (y + dy)) <= ancho
    if "bottom" not in lados:
        perimetro |= np.abs(ys - (y + h + dy)) <= ancho
    if ancla.get("kind", "perforation") != "physical_patch":
        region[~perimetro] = 0
    borde = cv2.Canny(np.uint8(np.clip(imagen, 0, 1) * 255), 25, 70)
    return cv2.bitwise_and(region, cv2.dilate(borde, np.ones((banda, banda), np.uint8)))


def informacion_angular(imagen, mascara):
    """Elimina traslación por complemento de Schur y mide observabilidad angular.

    El cociente devuelto es diagnóstico; no supone que píxeles vecinos o
    máscaras repetidas sean muestras de ruido independientes.
    """
    ys, xs = np.nonzero(mascara)
    if len(xs) < 20:
        return 0.0
    suave = cv2.GaussianBlur(imagen, (3, 3), 0.7)
    gx = cv2.Sobel(suave, cv2.CV_32F, 1, 0)[ys, xs].astype(float)
    gy = cv2.Sobel(suave, cv2.CV_32F, 0, 1)[ys, xs].astype(float)
    x = xs - xs.mean()
    y = ys - ys.mean()
    radio = np.sqrt(np.mean(x * x + y * y))
    if radio < 8:
        return 0.0
    G = np.column_stack([gx, gy])
    giro = (-y * gx + x * gy) / radio
    h = G.T @ G
    valores = np.linalg.eigvalsh(h)
    if valores[0] < 1e-5 * max(valores[1], 1e-12):
        return 0.0
    residual = giro - G @ np.linalg.lstsq(G, giro, rcond=None)[0]
    return float(np.dot(residual, residual) / max(np.sum(G * G), 1e-12))


def ventana_con_mascara(imagen, mascara, x, y, w, h):
    """Extrae una ventana y el soporte válido para el refinamiento enmascarado."""
    salida = np.zeros((h, w), np.float32)
    valida = np.zeros((h, w), np.uint8)
    H, W = imagen.shape
    x0 = max(0, x)
    y0 = max(0, y)
    x1 = min(W, x + w)
    y1 = min(H, y + h)
    if x1 > x0 and y1 > y0:
        salida[y0 - y : y1 - y, x0 - x : x1 - x] = imagen[y0:y1, x0:x1]
        valida[y0 - y : y1 - y, x0 - x : x1 - x] = mascara[y0:y1, x0:x1]
    return salida, valida


def normalizar_contraste(imagen, ancla, delta):
    """Normaliza intensidades sobre el soporte válido para comparar regiones físicas."""
    x, y, w, h = ancla["box"]
    dx, dy = delta
    H, W = imagen.shape
    zona = imagen[
        max(0, round(y + dy)) : min(H, round(y + h + dy)),
        max(0, round(x + dx)) : min(W, round(x + w + dx)),
    ]
    if zona.size < 20 or not np.isfinite(zona).all():
        return None
    bajo, alto = np.percentile(zona, [1, 99])
    if alto - bajo < 0.015:
        return None
    return np.ascontiguousarray(np.clip((imagen - bajo) / (alto - bajo), 0, 1), dtype=np.float32)


def medir_orientacion(referencia, actual, ancla, delta, config=Configuracion()):
    """Estima orientación local y coherencia de ida y vuelta sobre el contorno físico."""
    if delta is None:
        return {"valid": False, "reason": "no_position_seed"}
    if referencia.shape != actual.shape:
        return {"valid": False, "reason": "geometry_changed"}
    if ancla.get("kind", "perforation") == "film_edge":
        return {"valid": False, "reason": "edge_has_no_full_pose"}
    referencia = normalizar_contraste(referencia, ancla, [0, 0])
    actual = normalizar_contraste(actual, ancla, delta)
    if referencia is None or actual is None:
        return {"valid": False, "reason": "insufficient_physical_contrast"}
    pruebas = []
    for banda in config.bandas:
        mr = mascara_borde(referencia, ancla, [0, 0], banda)
        ma = mascara_borde(actual, ancla, delta, banda)
        cuenta = min(np.count_nonzero(mr), np.count_nonzero(ma))
        informacion = informacion_angular(referencia, mr)
        if cuenta < config.pixeles_minimos or informacion < config.informacion_minima:
            pruebas.append(
                {
                    "band": banda,
                    "valid": False,
                    "reason": "underconstrained",
                    "angular_information": informacion,
                }
            )
            continue
        ys, xs = np.nonzero(mr)
        x0 = int(xs.min()) - 20
        y0 = int(ys.min()) - 20
        ancho = int(xs.max() - xs.min()) + 41
        alto = int(ys.max() - ys.min()) + 41
        salto = np.rint(delta).astype(int)
        ref_local, mr_local = ventana_con_mascara(referencia, mr, x0, y0, ancho, alto)
        act_local, ma_local = ventana_con_mascara(
            actual, ma, x0 + salto[0], y0 + salto[1], ancho, alto
        )
        if np.count_nonzero(ma_local) < config.pixeles_minimos:
            pruebas.append(
                {"band": banda, "valid": False, "reason": "insufficient_visible_support"}
            )
            continue
        inicial = np.float32([[1, 0, delta[0] - salto[0]], [0, 1, delta[1] - salto[1]]])
        try:
            cc, m = cv2.findTransformECCWithMask(
                ref_local,
                act_local,
                mr_local,
                ma_local,
                inicial,
                cv2.MOTION_EUCLIDEAN,
                (cv2.TERM_CRITERIA_COUNT | cv2.TERM_CRITERIA_EPS, 120, 1e-6),
                3,
            )
            inversa = cv2.invertAffineTransform(m)
            cr, vuelta = cv2.findTransformECCWithMask(
                act_local,
                ref_local,
                ma_local,
                mr_local,
                inversa.copy(),
                cv2.MOTION_EUCLIDEAN,
                (cv2.TERM_CRITERIA_COUNT | cv2.TERM_CRITERIA_EPS, 120, 1e-6),
                3,
            )
            if (
                not np.isfinite([cc, cr]).all()
                or not np.isfinite(m).all()
                or not np.isfinite(vuelta).all()
            ):
                pruebas.append({"band": banda, "valid": False, "reason": "nonfinite_refinement"})
                continue
            cierre = np.vstack([vuelta, [0, 0, 1]]) @ np.vstack([m, [0, 0, 1]])
            x, y, w, h = ancla["box"]
            x -= x0
            y -= y0
            puntos = np.array([[x, y, 1], [x + w, y, 1], [x, y + h, 1], [x + w, y + h, 1.0]])
            error = float(np.max(np.linalg.norm((puntos @ cierre.T - puntos)[:, :2], axis=1)))
            angulo = float(np.degrees(np.arctan2(inversa[1, 0], inversa[0, 0])))
            valido = (
                min(cc, cr) >= config.puntuacion_minima
                and error <= config.ida_vuelta_max_px
                and abs(angulo) <= config.giro_max_grados
            )
            pruebas.append(
                {
                    "band": banda,
                    "valid": bool(valido),
                    "angle_deg": angulo,
                    "score": float(min(cc, cr)),
                    "roundtrip_px": error,
                    "angular_information": informacion,
                    "pixels": int(cuenta),
                }
            )
        except cv2.error:
            pruebas.append({"band": banda, "valid": False, "reason": "ecc_failed"})
    buenas = [p for p in pruebas if p["valid"]]
    if len(buenas) < 2:
        return {"valid": False, "reason": "insufficient_mask_agreement", "trials": pruebas}
    angulos = np.array([p["angle_deg"] for p in buenas])
    mediana = float(np.median(angulos))
    dispersion = float(np.max(np.abs(angulos - mediana)))
    if dispersion > 0.2:
        return {"valid": False, "reason": "mask_orientation_disagrees", "trials": pruebas}
    return {
        "valid": True,
        "angle_deg": mediana,
        "stability_deg": max(0.02, dispersion),
        "score": float(np.median([p["score"] for p in buenas])),
        "roundtrip_px": float(max(p["roundtrip_px"] for p in buenas)),
        "angular_information": float(min(p["angular_information"] for p in buenas)),
        "trials": pruebas,
    }


def seleccionar_direccion(pares, config=Configuracion()):
    """Elige una hipótesis de transporte solo cuando supera a la alternativa."""
    hipotesis = {}
    for par in pares:
        for h in par["hypotheses"]:
            if (
                h.get("valid")
                and h["score"] >= config.enlace_puntuacion_minima
                and h["roundtrip_px"] <= config.enlace_ida_vuelta_max_px
            ):
                hipotesis.setdefault((h["from_anchor"], h["to_anchor"]), []).append(h["score"])
    candidatas = [
        (float(np.median(v)), len(v), k)
        for k, v in hipotesis.items()
        if len(v) >= config.enlaces_minimos
    ]
    candidatas.sort(reverse=True)
    if not candidatas:
        return {"valid": False, "reason": "insufficient_transport_evidence"}
    if len(candidatas) > 1 and candidatas[0][0] - candidatas[1][0] < config.margen_direccion:
        return {"valid": False, "reason": "ambiguous_transport_identity", "candidates": candidatas}
    return {
        "valid": True,
        "from_anchor": candidatas[0][2][0],
        "to_anchor": candidatas[0][2][1],
        "median_score": candidatas[0][0],
        "support": candidatas[0][1],
    }


def fusionar_angulos(indices, absolutas, relativas, config=Configuracion()):
    """Resuelve un grafo de giros con incrementos medidos y referencias absolutas débiles.

    Las componentes sin referencia absoluta no producen medidas válidas.
    El sistema tridiagonal limita el uso de memoria en secuencias largas;
    no añade un término de suavizado de trayectoria.
    """
    posiciones = {i: j for j, i in enumerate(indices)}
    n = len(indices)
    ecuaciones = []
    vecinos = {i: set() for i in indices}
    anclados = set()
    for medida in absolutas:
        if not medida.get("valid") or medida["frame"] not in posiciones:
            continue
        ecuaciones.append(
            (
                posiciones[medida["frame"]],
                None,
                medida["angle_deg"],
                np.hypot(config.variacion_forma_grados, medida["stability_deg"]),
            )
        )
        anclados.add(medida["frame"])
    for medida in relativas:
        i, j = medida["previous"], medida["frame"]
        if not medida.get("valid") or i not in posiciones or j not in posiciones:
            continue
        if posiciones[j] != posiciones[i] + 1:
            raise ValueError("Los enlaces deben conectar capturas consecutivas del tramo.")
        ecuaciones.append(
            (
                posiciones[j],
                posiciones[i],
                medida["angle_deg"],
                max(config.precision_enlace_grados, medida["stability_deg"]),
            )
        )
        vecinos[i].add(j)
        vecinos[j].add(i)
    # Una componente sin observaciones absolutas no tiene un ángulo global
    # observable. Conservar la medida de base sin elegir cero arbitrariamente.
    validos = set(anclados)
    pendientes = list(anclados)
    while pendientes:
        i = pendientes.pop()
        for j in vecinos[i] - validos:
            validos.add(j)
            pendientes.append(j)
    if not ecuaciones:
        return {i: {"valid": False, "reason": "unanchored_component"} for i in indices}
    # Los incrementos adyacentes medidos producen un sistema normal tridiagonal.
    # Cada iteración IRLS usa memoria y tiempo O(n), incluso en bobinas largas.
    # No hay suavizado de trayectoria. Las componentes sin ancla se fijan solo
    # para resolver el sistema y nunca se devuelven como medidas válidas.
    actual = np.array([e[0] for e in ecuaciones])
    previo = np.array([-1 if e[1] is None else e[1] for e in ecuaciones])
    b = np.array([e[2] for e in ecuaciones])
    sigma = np.array([e[3] for e in ecuaciones])
    pesos = 1 / sigma**2
    relativa = previo >= 0
    no_anclados = np.array([i not in validos for i in indices])
    for _ in range(8):
        diagonal = np.bincount(actual, weights=pesos, minlength=n).astype(float)
        rhs = np.bincount(actual, weights=pesos * b, minlength=n).astype(float)
        diagonal += np.bincount(previo[relativa], weights=pesos[relativa], minlength=n)
        rhs -= np.bincount(previo[relativa], weights=(pesos * b)[relativa], minlength=n)
        diagonal[no_anclados] += 1.0
        inferior = -np.bincount(previo[relativa], weights=pesos[relativa], minlength=n)[
            : max(0, n - 1)
        ]
        superior = inferior.copy()
        for k in range(1, n):
            f = inferior[k - 1] / diagonal[k - 1]
            diagonal[k] -= f * superior[k - 1]
            rhs[k] -= f * rhs[k - 1]
        x = np.zeros(n)
        x[-1] = rhs[-1] / diagonal[-1]
        for k in range(n - 2, -1, -1):
            x[k] = (rhs[k] - superior[k] * x[k + 1]) / diagonal[k]
        prediccion = x[actual].copy()
        prediccion[relativa] -= x[previo[relativa]]
        normalizados = np.abs(prediccion - b) / sigma
        nuevos = (1 / sigma**2) * np.minimum(1, 1.5 / np.maximum(normalizados, 1e-12))
        if np.allclose(nuevos, pesos, atol=1e-6, rtol=1e-5):
            break
        pesos = nuevos
    return {
        i: (
            {
                "valid": True,
                "angle_deg": float(x[posiciones[i]]),
                "method": "measured_increment_pose_graph",
            }
            if i in validos and abs(x[posiciones[i]]) <= config.giro_max_grados
            else {"valid": False, "reason": "unanchored_component_or_motion_limit"}
        )
        for i in indices
    }


def pose_con_giro(fila, angulo, meta_referencia):
    """Construye pose rígida en píxeles originales equilibrando los votos por perforación."""
    S = np.asarray(fila["metadata"]["analysis_to_original"])
    R = np.asarray(meta_referencia["analysis_to_original"])
    t = np.radians(angulo)
    giro = np.array([[np.cos(t), -np.sin(t)], [np.sin(t), np.cos(t)]])
    deltas = []
    for o in fila["anchors"]:
        if o.get("kind") == "film_edge":
            continue
        partes = [p for p in o.get("landmarks", []) if p.get("valid")]
        if not partes and o.get("valid"):
            partes = [o]
        if not partes:
            continue
        actual = (np.array([[*p["current_center"], 1.0] for p in partes]) @ S.T)[:, :2]
        ref = (np.array([[*p["reference_center"], 1.0] for p in partes]) @ R.T)[:, :2]
        deltas.append(np.median(ref - actual @ giro.T, axis=0))
    if not deltas:
        return None
    matriz = np.eye(3)
    matriz[:2, :2] = giro
    matriz[:2, 2] = np.median(deltas, axis=0)
    return {
        "matrix_source_to_reference_original": matriz.tolist(),
        "matrix": (np.linalg.inv(R) @ matriz @ S).tolist(),
    }
