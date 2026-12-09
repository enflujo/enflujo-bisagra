"""Consenso físico y transformación del fotograma actual a la referencia.

Las matrices homogéneas multiplican vectores columna (x, y, 1). El ajuste
trabaja en píxeles de análisis; convertir_resultado prepara la matriz que
se aplica a los originales. El contenido de la escena solo aporta diagnóstico.
"""

import cv2
import numpy as np


def ajustar_puntos(observaciones, dimensiones, ajustes):
    """Estima traslación o giro rígido por consenso de centros físicos válidos.

    Devuelve status, reason y matrix; matrix es None si falta evidencia.
    La rotación exige referencias separadas y una mejora suficiente del
    residuo. dimensiones se expresa como (alto, ancho) de análisis.
    """
    buenos = [(i, o) for i, o in enumerate(observaciones) if o["valid"]]
    if not buenos:
        return {"status": "review", "reason": "no_physical_reference", "matrix": None}
    actual = np.array([o["current_center"] for _, o in buenos])
    referencia = np.array([o["reference_center"] for _, o in buenos])
    desplazamientos = referencia - actual
    tol = ajustes["anchor_residual_max_px"]
    # Exigir consenso de traslación sin confiar en un ancla dañada entre varias.
    distancias = np.linalg.norm(desplazamientos[:, None] - desplazamientos[None, :], axis=2)
    soportes = distancias < tol
    ganador = int(np.argmax(soportes.sum(1)))
    coincidentes = soportes[ganador]
    traslacion_consensus = not (len(buenos) > 1 and coincidentes.sum() <= len(buenos) / 2)
    delta = np.median(desplazamientos[coincidentes], axis=0)
    matriz = np.eye(3)
    matriz[:2, 2] = delta
    modelo = "translation"
    residuo = float(np.sqrt(np.mean(np.sum((desplazamientos[coincidentes] - delta) ** 2, axis=1))))
    giro_evidence = None
    # El modelo rígido puede resolver desacuerdos debidos a un giro real si hay
    # varias anclas bien separadas y un consenso suficiente entre todas ellas.
    if (
        ajustes["model"] == "rigid-auto"
        and len(buenos) >= ajustes["rotation_min_anchors"]
        and all(o.get("rotation_eligible", True) for _, o in buenos)
    ):
        M, mascara = cv2.estimateAffinePartial2D(
            actual, referencia, method=cv2.RANSAC, ransacReprojThreshold=tol, maxIters=1000
        )
        if M is not None:
            conservar = mascara.ravel().astype(bool)
            amplitud = np.linalg.norm(np.ptp(actual[conservar], axis=0)) if conservar.any() else 0
            escala = float(np.hypot(M[0, 0], M[1, 0]))
            angulo = float(np.degrees(np.arctan2(M[1, 0], M[0, 0])))
            if (
                conservar.sum() >= ajustes["rotation_min_anchors"]
                and conservar.sum() > len(buenos) / 2
                and amplitud >= ajustes["rotation_min_span_fraction"] * np.hypot(*dimensiones)
            ):
                p = actual[conservar]
                q = referencia[conservar]
                u, _, vt = np.linalg.svd((p - p.mean(0)).T @ (q - q.mean(0)))
                R = vt.T @ u.T
                if np.linalg.det(R) < 0:
                    vt[-1] *= -1
                    R = vt.T @ u.T
                t = q.mean(0) - R @ p.mean(0)
                error = float(np.sqrt(np.mean(np.sum((p @ R.T + t - q) ** 2, axis=1))))
                traslacion = float(
                    np.sqrt(np.mean(np.sum(((q - p) - np.median(q - p, axis=0)) ** 2, axis=1)))
                )
                giro_evidence = {
                    "anchors": int(conservar.sum()),
                    "span_px": float(amplitud),
                    "angle_deg": angulo,
                    "unconstrained_scale": escala,
                    "translation_residual_px": traslacion,
                    "rigid_residual_px": error,
                }
                if (
                    abs(escala - 1) < ajustes["scale_tolerance"]
                    and abs(angulo) <= ajustes["max_rotation_deg"]
                    and error < tol
                    and traslacion - error > ajustes["rotation_gain_min"]
                ):
                    matriz[:2, :2] = R
                    matriz[:2, 2] = t
                    modelo = "rigid"
                    coincidentes = conservar
                    residuo = error
    if modelo == "translation" and not traslacion_consensus:
        return {"status": "review", "reason": "physical_references_disagree", "matrix": None}
    if np.linalg.norm(matriz[:2, 2]) > ajustes["max_translation_fraction"] * np.hypot(*dimensiones):
        return {"status": "review", "reason": "displacement_outside_capture_limits", "matrix": None}
    return {
        "status": "accepted",
        "reason": "physical_consensus",
        "matrix": matriz.tolist(),
        "model": modelo,
        "inlier_anchors": [buenos[i][0] for i in np.where(coincidentes)[0]],
        "residual_analysis_px": residuo,
        "rotation_evidence": giro_evidence,
        "quality": float(np.median([buenos[i][1]["quality"] for i in np.where(coincidentes)[0]])),
    }


def ajustar_geometria(observaciones, dimensiones, ajustes):
    """Combina centros, esquinas y bordes sin exceder lo que cada uno observa.

    Devuelve una transformación actual→referencia aceptada o un motivo de
    revisión. En physical-auto contrasta geometría local y traslación de
    regiones. Los bordes solo restringen su eje normal y no vetan un giro
    con una medición de traslación incompatible.
    """
    puntos = [{**o, "valid": False} if o.get("kind") == "film_edge" else o for o in observaciones]
    ajustes_puntos = (
        {**ajustes, "model": "rigid-auto"} if ajustes.get("model") == "physical-auto" else ajustes
    )
    resultado = ajustar_puntos(puntos, dimensiones, ajustes_puntos)
    if ajustes.get("model") == "physical-auto":
        from .geometria_local import (
            ajustar_geometria_local,
            ajustar_traslacion_regiones,
            confirmar_giro_local,
        )

        geometria = ajustar_geometria_local(observaciones, dimensiones, ajustes)
        regiones = ajustar_traslacion_regiones(observaciones, dimensiones, ajustes)
        escala_valida = (
            geometria is None
            or geometria["status"] == "accepted"
            or abs(geometria["physical_geometry"]["unconstrained_scale"] - 1)
            <= ajustes["scale_tolerance"]
        )
        if geometria is not None:
            if geometria["status"] == "accepted":
                giro = confirmar_giro_local(observaciones, geometria)
                if regiones is None or giro["confirmed"]:
                    resultado = geometria
                    resultado["physical_geometry"]["rotation_test"] = giro
                else:
                    resultado = regiones
                    resultado["physical_geometry"]["rotation_test"] = giro
            elif regiones is not None and escala_valida:
                resultado = regiones
                resultado["local_geometry_failure"] = geometria
            elif resultado["status"] != "accepted" or sum(o["valid"] for o in puntos) >= 2:
                resultado = geometria
            else:
                # Una esquina aislada de una perforación fallida no puede vetar una
                # coincidencia bidimensional inequívoca de la única referencia fiable.
                resultado["local_geometry_failure"] = geometria
        elif regiones is not None and resultado.get("model") != "rigid":
            resultado = regiones
    bordes = [
        (i, o) for i, o in enumerate(observaciones) if o["valid"] and o.get("kind") == "film_edge"
    ]
    if not bordes:
        return resultado
    tolerance = ajustes["anchor_residual_max_px"]
    restricciones = {}
    for i, o in bordes:
        restricciones.setdefault(o["normal_axis"], []).append((i, o))
    if resultado["status"] == "accepted":
        if resultado["model"] == "rigid":
            # Un perfil unidimensional no mide giro. No vetar un ajuste rígido
            # con una medida incompatible que solo describe traslación.
            resultado["edge_validation"] = "not_applicable_to_rotation"
            return resultado
        delta = np.asarray(resultado["matrix"])[:2, 2]
        if any(
            abs(o["correction"] - delta[0 if eje == "x" else 1]) > tolerance
            for eje, elementos in restricciones.items()
            for _, o in elementos
        ):
            return {"status": "review", "reason": "physical_edge_disagrees", "matrix": None}
        resultado["supporting_edge_anchors"] = [i for i, _ in bordes]
        return resultado
    # Los bordes recuperan traslación si ambos ejes independientes son observables.
    if resultado["reason"] != "no_physical_reference":
        return resultado
    if set(restricciones) != set(["x", "y"]):
        return {
            "status": "review",
            "reason": "physical_reference_underconstrained",
            "matrix": None,
            "observed_axes": list(restricciones),
        }
    desplazamiento = []
    for eje in ["x", "y"]:
        valores = np.array([o["correction"] for _, o in restricciones[eje]])
        if np.ptp(valores) > tolerance:
            return {"status": "review", "reason": "physical_edges_disagree", "matrix": None}
        desplazamiento.append(float(np.median(valores)))
    if np.linalg.norm(desplazamiento) > ajustes["max_translation_fraction"] * np.hypot(
        *dimensiones
    ):
        return {"status": "review", "reason": "displacement_outside_capture_limits", "matrix": None}
    matriz = np.eye(3)
    matriz[:2, 2] = desplazamiento
    return {
        "status": "accepted",
        "reason": "independent_physical_edges",
        "matrix": matriz.tolist(),
        "model": "translation",
        "inlier_anchors": [i for i, _ in bordes],
        "quality": float(min(o["quality"] for _, o in bordes)),
    }


def a_original(matriz, metadatos_fuente, metadatos_referencia):
    """Lleva una matriz de análisis a coordenadas originales de centros de píxel.

    Compone R @ matriz @ inversa(S), donde S y R son los mapas del
    fotograma fuente y de referencia. Devuelve una lista JSON de 3×3.
    """
    S = np.asarray(metadatos_fuente["analysis_to_original"])
    R = np.asarray(metadatos_referencia["analysis_to_original"])
    return (R @ np.asarray(matriz) @ np.linalg.inv(S)).tolist()


def convertir_resultado(resultado, observaciones, metadatos_fuente, metadatos_referencia):
    """Prepara una copia aceptada con la transformación de los originales.

    Para consenso de esquinas vuelve a ajustar los puntos en píxeles
    originales: una reducción con escalas x/y ligeramente distintas no
    debe introducir cizalla artificial. Un resultado rechazado se devuelve
    sin cambios. Las dos matrices conservan la dirección actual→referencia.
    """
    if resultado["status"] != "accepted":
        return resultado
    resultado = {**resultado}
    if resultado["reason"] != "physical_landmark_consensus":
        resultado["matrix_source_to_reference_original"] = a_original(
            resultado["matrix"], metadatos_fuente, metadatos_referencia
        )
        return resultado
    from .geometria_local import rigida

    actual = []
    referencia = []
    grupos = []
    calidad = []
    for dato in resultado["physical_geometry"]["inliers"]:
        indice = dato["anchor"]
        nombre = dato["corner"]
        parte = next(
            p for p in observaciones[indice]["landmarks"] if p["corner"] == nombre and p["valid"]
        )
        actual.append([*parte["current_center"], 1.0])
        referencia.append([*parte["reference_center"], 1.0])
        grupos.append(indice)
        calidad.append(max(0.01, min(1.0, parte["quality"])))
    S = np.asarray(metadatos_fuente["analysis_to_original"])
    R = np.asarray(metadatos_referencia["analysis_to_original"])
    pesos = np.array(calidad) / np.array([grupos.count(g) for g in grupos])
    matriz = rigida((np.array(actual) @ S.T)[:, :2], (np.array(referencia) @ R.T)[:, :2], pesos)
    resultado["matrix_source_to_reference_original"] = matriz.tolist()
    resultado["matrix"] = (np.linalg.inv(R) @ matriz @ S).tolist()
    resultado["physical_geometry"] = {
        **resultado["physical_geometry"],
        "fit_coordinates": "original_pixel_centers",
    }
    return resultado


def diagnostico_contenido(referencia, actual, roi):
    """Mide desplazamiento de escena dentro de una zona normalizada.

    Devuelve un diagnóstico por correlación de fase o un motivo de falta
    de datos. Nunca usa el movimiento de escena para corregir la película.
    """
    h, w = actual.shape
    x0, y0, x1, y1 = [round(v * s) for v, s in zip(roi, [w, h, w, h])]
    a = referencia[y0:y1, x0:x1].copy()
    b = actual[y0:y1, x0:x1].copy()
    if a.shape != b.shape or min(a.std(), b.std()) < 0.01:
        return {"status": "unavailable", "reason": "low_texture_or_geometry"}
    delta, puntuacion = cv2.phaseCorrelate(
        a, b, cv2.createHanningWindow((a.shape[1], a.shape[0]), cv2.CV_32F)
    )
    if not np.all(np.isfinite(delta)):
        return {"status": "unavailable", "reason": "nonfinite"}
    return {
        "status": "diagnostic_only",
        "displacement_analysis_px": list(delta),
        "response": float(puntuacion),
        "used_for_correction": False,
    }
