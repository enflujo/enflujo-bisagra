"""Regiones verificadas del soporte y bordes de película.

Una región con textura puede observar dos ejes. Un borde solo observa su
normal: no permite inferir por sí mismo una transformación bidimensional.
"""

import cv2
import numpy as np

from .detectores import region_pixeles


def calibrar_referencia_fisica(g, ancla):
    """Calibra una región o un borde que el operador verificó como físico.

    Devuelve el ancla y su plantilla. Una región necesita textura en dos
    ejes y una plantilla dentro de la búsqueda; un borde declara su normal.
    Rechaza referencias sin verificación o sin contraste suficiente.
    """
    if not ancla.get("physical_verified", False):
        raise ValueError(
            "Las referencias adicionales requieren verificación física explícita; el borde de la ventanilla no es el de la película"
        )
    tipo = ancla["kind"]
    zona = ancla.get("template_roi", ancla["roi"])
    x, y, ex, ey = region_pixeles(zona, g.shape)
    sx, sy, se, be = region_pixeles(ancla["roi"], g.shape)
    if not (sx <= x < ex <= se and sy <= y < ey <= be):
        raise ValueError("La plantilla debe estar dentro de la zona de búsqueda")
    region = g[y:ey, x:ex].copy()
    if min(region.shape) < 8 or float(region.std()) < 0.015:
        raise ValueError("La región física no tiene suficiente contraste")
    if tipo == "physical_patch":
        if "template_roi" not in ancla:
            raise ValueError(
                "La región física requiere una plantilla dentro de su zona de búsqueda"
            )
        dx = cv2.Sobel(region, cv2.CV_32F, 1, 0)
        dy = cv2.Sobel(region, cv2.CV_32F, 0, 1)
        autovalores = np.linalg.eigvalsh(
            [[np.mean(dx * dx), np.mean(dx * dy)], [np.mean(dx * dy), np.mean(dy * dy)]]
        )
        if autovalores[0] < 0.01 * autovalores[1]:
            raise ValueError(
                "La región solo observa un eje; configura una referencia de borde de película"
            )
        if ancla.get("polarity", "bright") == "dark":
            region = 1 - region
    elif tipo != "film_edge":
        raise ValueError("Referencia física desconocida")
    return {**ancla, "box": [x, y, ex - x, ey - y], "center": [(x + ex) / 2, (y + ey) / 2]}, region


def perfil_borde(region, eje):
    # La mediana suprime arañazos aislados; el borde debe atravesar la mayor parte de la zona.
    """Reduce la región por mediana y obtiene el gradiente según su eje normal."""
    v = np.median(region, axis=0 if eje == "x" else 1).astype(np.float32)
    suavizado = cv2.GaussianBlur(v.reshape(1, -1), (5, 1), 0.8).ravel()
    return np.gradient(suavizado)


def localizar_borde(actual, plantilla, ancla, ajustes):
    """Mide el desplazamiento de un borde exclusivamente sobre su normal.

    Compara perfiles con refinamiento subpíxel. Devuelve una observación
    con correction en píxeles o un fallo explícito de fiabilidad; no
    inventa la componente tangencial que el borde no permite observar.
    """
    x, y, ex, ey = region_pixeles(ancla["roi"], actual.shape)
    region = actual[y:ey, x:ex]
    eje = ancla["normal_axis"]
    a = perfil_borde(plantilla, eje)
    b = perfil_borde(region, eje)
    mostrar_error = {
        "valid": False,
        "reason": "edge_unreliable",
        "kind": "film_edge",
        "observed_axes": [eje],
    }
    if len(a) != len(b) or max(np.max(np.abs(a)), np.max(np.abs(b))) < 0.015:
        return mostrar_error
    radio = min(round(len(a) * 0.3), ajustes["edge_search_px"])
    retardos = np.arange(-radio, radio + 1)
    puntuaciones = []
    for retardo in retardos:
        if retardo >= 0:
            u = a[: len(a) - retardo]
            v = b[retardo:]
        else:
            u = a[-retardo:]
            v = b[: len(b) + retardo]
        norma = np.linalg.norm(u) * np.linalg.norm(v)
        puntuaciones.append(float(np.dot(u, v) / norma) if norma > 1e-8 else -1.0)
    puntuaciones = np.array(puntuaciones)
    indice = int(np.argmax(puntuaciones))
    mejor = float(puntuaciones[indice])
    otra = puntuaciones.copy()
    otra[max(0, indice - 3) : indice + 4] = -1
    separacion = mejor - float(otra.max())
    if (
        indice in (0, len(puntuaciones) - 1)
        or mejor < ajustes["edge_score_min"]
        or separacion < ajustes["peak_gap_min"]
    ):
        return {**mostrar_error, "score": mejor, "peak_gap": separacion}
    izquierda, central, derecha = puntuaciones[indice - 1 : indice + 2]
    denominador = izquierda - 2 * central + derecha
    desfase = 0.5 * (izquierda - derecha) / denominador if abs(denominador) > 1e-8 else 0
    desplazamiento = float(retardos[indice] + np.clip(desfase, -0.5, 0.5))
    return {
        "valid": True,
        "reason": "physical_edge",
        "kind": "film_edge",
        "observed_axes": [eje],
        "normal_axis": eje,
        "correction": -desplazamiento,
        "quality": mejor,
        "peak_gap": separacion,
    }
