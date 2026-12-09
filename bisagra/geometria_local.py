"""Pose rígida a partir de partes físicas medidas de forma independiente."""

from itertools import combinations

import numpy as np


def ajustar_traslacion_regiones(observaciones, dimensiones, ajustes):
    """Busca una traslación común acotando el residuo de cada región.

    Dos medidas separadas hasta el doble de la tolerancia pueden admitir
    una solución común. Exige mayoría y al menos dos regiones; devuelve
    None si no existe consenso dentro del límite de desplazamiento.
    """
    buenos = [
        (i, o) for i, o in enumerate(observaciones) if o["valid"] and o.get("kind") != "film_edge"
    ]
    if len(buenos) < 2:
        return None
    desplazamientos = np.array(
        [np.array(o["reference_center"]) - o["current_center"] for _, o in buenos]
    )
    tolerancia = ajustes["anchor_residual_max_px"]
    incertidumbres = np.array(
        [min(tolerancia * 0.25, max(0.0, o.get("roundtrip_px", 0.0)) * 0.5) for _, o in buenos]
    )
    limites = tolerancia + incertidumbres
    candidatas = list(desplazamientos) + [
        np.median(desplazamientos, axis=0),
        np.average(desplazamientos, axis=0, weights=1 / limites**2),
    ]
    for i, j in combinations(range(len(buenos)), 2):
        candidatas.append((desplazamientos[i] + desplazamientos[j]) / 2)
        candidatas.append(
            (desplazamientos[i] * limites[j] + desplazamientos[j] * limites[i])
            / (limites[i] + limites[j])
        )
    mejor = None
    for delta in candidatas:
        errores = np.linalg.norm(desplazamientos - delta, axis=1)
        conservar = errores < limites
        if conservar.sum() < 2 or conservar.sum() <= len(buenos) / 2:
            continue
        puntuacion = (
            int(conservar.sum()),
            float(-np.mean((errores[conservar] / limites[conservar]) ** 2)),
        )
        if mejor is None or puntuacion > mejor[0]:
            mejor = (puntuacion, delta, conservar, errores)
    if mejor is None:
        return None
    _, delta, conservar, errores = mejor
    if np.linalg.norm(delta) > ajustes["max_translation_fraction"] * np.hypot(*dimensiones):
        return None
    matriz = np.eye(3)
    matriz[:2, 2] = delta
    return {
        "status": "accepted",
        "reason": "physical_region_consensus",
        "matrix": matriz.tolist(),
        "model": "translation",
        "inlier_anchors": [buenos[i][0] for i in np.flatnonzero(conservar)],
        "residual_analysis_px": float(np.sqrt(np.mean(errores[conservar] ** 2))),
        "quality": float(np.median([buenos[i][1]["quality"] for i in np.flatnonzero(conservar)])),
        "rotation_evidence": None,
        "physical_geometry": {
            "method": "bounded_region_translation",
            "max_residual_px": float(np.max(errores[conservar])),
            "base_residual_limit_px": float(tolerancia),
            "regions": [
                {
                    "anchor": buenos[i][0],
                    "residual_px": float(errores[i]),
                    "measurement_uncertainty_px": float(incertidumbres[i]),
                    "residual_limit_px": float(limites[i]),
                }
                for i in np.flatnonzero(conservar)
            ],
        },
    }


def rigida(actual, referencia, pesos):
    """Ajusta una matriz rígida 3×3 de puntos actuales a puntos de referencia.

    Recibe arreglos N×2 y pesos de suma positiva. Normaliza los pesos y
    resuelve por SVD, evitando reflexiones. Devuelve un arreglo NumPy.
    """
    pesos = pesos / pesos.sum()
    centro_actual = pesos @ actual
    centro_referencia = pesos @ referencia
    u, _, vt = np.linalg.svd(
        (actual - centro_actual).T @ ((referencia - centro_referencia) * pesos[:, None])
    )
    giro = vt.T @ u.T
    if np.linalg.det(giro) < 0:
        vt[-1] *= -1
        giro = vt.T @ u.T
    matriz = np.eye(3)
    matriz[:2, :2] = giro
    matriz[:2, 2] = centro_referencia - giro @ centro_actual
    return matriz


def confirmar_giro_local(observaciones, geometria):
    """Contrasta el giro global con orientaciones medidas dentro de cada región.

    La posición relativa de perforaciones puede variar por el perforado.
    Antes de preferir giro a una traslación suficiente, exige orientación
    local compatible y mayor que su incertidumbre. Devuelve el diagnóstico
    y la marca confirmed, sin modificar la geometría recibida.
    """
    angulo = geometria["rotation_evidence"]["angle_deg"]
    grupos = {}
    for dato in geometria["physical_geometry"]["inliers"]:
        indice = dato["anchor"]
        nombre = dato["corner"]
        parte = next(
            p for p in observaciones[indice]["landmarks"] if p["corner"] == nombre and p["valid"]
        )
        grupos.setdefault(indice, []).append(parte)
    pruebas = []
    for indice, partes in grupos.items():
        if len(partes) < 2:
            continue
        actual = np.array([p["current_center"] for p in partes])
        referencia = np.array([p["reference_center"] for p in partes])
        amplitud = np.linalg.norm(np.ptp(referencia, axis=0))
        if amplitud < 12:
            continue
        local = rigida(actual, referencia, np.ones(len(partes)))
        giro = float(np.degrees(np.arctan2(local[1, 0], local[0, 0])))
        precision = max(0.1, max(p.get("roundtrip_px", 0.0) for p in partes))
        incertidumbre = float(np.degrees(np.arctan2(2 * precision, amplitud)))
        compatible = (
            abs(angulo) > incertidumbre
            and abs(giro) > incertidumbre
            and abs(giro - angulo) <= incertidumbre
        )
        pruebas.append(
            {
                "anchor": indice,
                "angle_deg": giro,
                "uncertainty_deg": incertidumbre,
                "supports_rotation": compatible,
            }
        )
    apoyos = sum(p["supports_rotation"] for p in pruebas)
    confirmado = bool(pruebas) and apoyos >= min(2, len(pruebas)) and apoyos > len(pruebas) / 2
    return {"confirmed": confirmado, "candidate_angle_deg": angulo, "regions": pruebas}


def ajustar_geometria_local(observaciones, dimensiones, ajustes):
    """Ajusta pose rígida por consenso de partes físicas con identidad única.

    Equilibra los votos entre perforaciones, comprueba escala y amplitud
    y devuelve evidencia y residuos de los puntos usados. Devuelve None
    si falta geometría observable, o un resultado de revisión si discrepa.
    """
    puntos = []
    identidades = set()
    for indice, o in enumerate(observaciones):
        for parte in o.get("landmarks", []):
            if not parte.get("valid"):
                continue
            actual = np.asarray(parte["current_center"], float)
            referencia = np.asarray(parte["reference_center"], float)
            if (
                actual.shape != (2,)
                or referencia.shape != (2,)
                or not np.isfinite([actual, referencia]).all()
            ):
                continue
            identidad = tuple(np.round(referencia, 3))
            if identidad in identidades:
                continue
            identidades.add(identidad)
            puntos.append((indice, parte, actual, referencia))
    if len(puntos) < 3:
        return None
    grupos = np.array([p[0] for p in puntos])
    actual = np.array([p[2] for p in puntos])
    referencia = np.array([p[3] for p in puntos])
    if len(set(grupos)) < 2:
        return None
    tolerancia = ajustes["anchor_residual_max_px"]
    amplitud_minima = ajustes["rotation_min_span_fraction"] * np.hypot(*dimensiones)
    if np.linalg.norm(np.ptp(referencia, axis=0)) < amplitud_minima:
        return None
    fallo = {
        "status": "review",
        "reason": "physical_geometry_disagrees",
        "matrix": None,
        "physical_geometry": {
            "method": "independent_corner_rigid_fit",
            "measured_landmarks": len(puntos),
        },
    }
    radio_actual = np.sum((actual - actual.mean(0)) ** 2)
    radio_referencia = np.sum((referencia - referencia.mean(0)) ** 2)
    fallo["physical_geometry"]["unconstrained_scale"] = (
        float(np.sqrt(radio_referencia / radio_actual)) if radio_actual > 1e-8 else 0.0
    )
    calidad = np.array([max(0.01, min(1.0, p[1]["quality"])) for p in puntos])
    # Dar la misma influencia total a cada perforación, aunque esté recortada.
    pesos = calidad / np.array([sum(grupos == g) for g in grupos])
    centro = np.array([(dimensiones[1] - 1) / 2, (dimensiones[0] - 1) / 2])
    candidatas = []
    for i, j in combinations(range(len(puntos)), 2):
        if grupos[i] == grupos[j]:
            continue
        tramo = np.linalg.norm(referencia[i] - referencia[j])
        tramo_actual = np.linalg.norm(actual[i] - actual[j])
        if tramo < amplitud_minima or abs(tramo_actual / tramo - 1) > ajustes["scale_tolerance"]:
            continue
        matriz = rigida(actual[[i, j]], referencia[[i, j]], np.ones(2))
        angulo = abs(np.degrees(np.arctan2(matriz[1, 0], matriz[0, 0])))
        if angulo > ajustes["max_rotation_deg"]:
            continue
        errores = np.linalg.norm(actual @ matriz[:2, :2].T + matriz[:2, 2] - referencia, axis=1)
        conservar = errores < tolerancia
        if (
            conservar.sum() < 3
            or conservar.sum() <= len(puntos) / 2
            or len(set(grupos[conservar])) < 2
        ):
            continue
        candidatas.append(
            (float(pesos[conservar].sum()), float(-np.median(errores[conservar])), conservar)
        )
    if not candidatas:
        return fallo
    _, _, conservar = max(candidatas, key=lambda c: (c[0], c[1]))
    for _ in range(3):
        matriz = rigida(actual[conservar], referencia[conservar], pesos[conservar])
        errores = np.linalg.norm(actual @ matriz[:2, :2].T + matriz[:2, 2] - referencia, axis=1)
        nuevos = errores < tolerancia
        if np.array_equal(nuevos, conservar):
            break
        if nuevos.sum() < 3 or nuevos.sum() <= len(puntos) / 2 or len(set(grupos[nuevos])) < 2:
            return fallo
        conservar = nuevos
    matriz = rigida(actual[conservar], referencia[conservar], pesos[conservar])
    errores = np.linalg.norm(actual @ matriz[:2, :2].T + matriz[:2, 2] - referencia, axis=1)
    angulo = float(np.degrees(np.arctan2(matriz[1, 0], matriz[0, 0])))
    amplitud = float(np.linalg.norm(np.ptp(referencia[conservar], axis=0)))
    if (
        amplitud < amplitud_minima
        or abs(angulo) > ajustes["max_rotation_deg"]
        or np.max(errores[conservar]) >= tolerancia
    ):
        return fallo
    # Rechazar cambios de escala no observables aunque un subconjunto encaje.
    a = actual[conservar]
    b = referencia[conservar]
    w = pesos[conservar] / pesos[conservar].sum()
    radio_a = np.sum(w * np.sum((a - w @ a) ** 2, axis=1))
    radio_b = np.sum(w * np.sum((b - w @ b) ** 2, axis=1))
    escala = float(np.sqrt(radio_b / radio_a)) if radio_a > 1e-8 else 0.0
    if abs(escala - 1) > ajustes["scale_tolerance"]:
        return fallo
    movimiento = matriz[:2, :2] @ centro + matriz[:2, 2] - centro
    if np.linalg.norm(movimiento) > ajustes["max_translation_fraction"] * np.hypot(*dimensiones):
        return fallo
    residuo = float(np.sqrt(np.average(errores[conservar] ** 2, weights=pesos[conservar])))
    return {
        "status": "accepted",
        "reason": "physical_landmark_consensus",
        "matrix": matriz.tolist(),
        "model": "rigid",
        "inlier_anchors": sorted(set(grupos[conservar].tolist())),
        "residual_analysis_px": residuo,
        "quality": float(np.average(calidad[conservar], weights=pesos[conservar])),
        "rotation_evidence": {
            "landmarks": int(conservar.sum()),
            "anchors": len(set(grupos[conservar])),
            "span_px": amplitud,
            "angle_deg": angulo,
            "unconstrained_scale": escala,
            "rigid_residual_px": residuo,
        },
        "physical_geometry": {
            "method": "independent_corner_rigid_fit",
            "measured_landmarks": len(puntos),
            "inliers": [
                {
                    "anchor": puntos[i][0],
                    "corner": puntos[i][1]["corner"],
                    "residual_px": float(errores[i]),
                }
                for i in np.flatnonzero(conservar)
            ],
        },
    }
