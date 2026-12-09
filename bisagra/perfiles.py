"""Identidad de la película y geometría de captura independientes."""

import math

FORMATOS = {
    "8mm": {
        "nominal_width_mm": 8,
        "layout": "perforaciones laterales; especificar orientación de captura",
    },
    "super8": {
        "nominal_width_mm": 8,
        "layout": "perforaciones laterales; geometría independiente del formato 8 normal",
    },
    "9.5mm": {
        "nominal_width_mm": 9.5,
        "layout": "perforaciones centrales entre imágenes; usar zonas específicas",
    },
    "16mm": {"nominal_width_mm": 16, "layout": "uno o dos bordes perforados; especificar variante"},
    "35mm": {
        "nominal_width_mm": 35,
        "layout": "especificar familia, paso y perforaciones por fotograma",
    },
    "custom": {"nominal_width_mm": None, "layout": "referencias físicas definidas por el usuario"},
}

PREDETERMINADOS = {
    "max_width": 1200,
    "model": "translation",
    "template_score_min": 0.65,
    "peak_gap_min": 0.025,
    "ecc_min": 0.8,
    "roundtrip_max_px": 2.0,
    "anchor_residual_max_px": 2.0,
    "max_translation_fraction": 0.2,
    "max_rotation_deg": 2.0,
    "rotation_min_anchors": 3,
    "rotation_min_span_fraction": 0.25,
    "rotation_gain_min": 0.5,
    "scale_tolerance": 0.01,
    "temporal_jump_warning_fraction": 0.04,
    "content_roi": [0.25, 0.22, 0.85, 0.78],
    "partial_enabled": True,
    "partial_score_min": 0.82,
    "partial_consensus_px": 1.5,
    "edge_search_px": 60,
    "edge_score_min": 0.85,
    "segment_failure_run": 3,
    "segment_jump_run": 3,
}


def validar_perfil(perfil):
    """Valida un perfil y devuelve una copia con los ajustes predeterminados.

    Comprueba formato, referencias, zonas normalizadas y límites del motor.
    Las dimensiones físicas requieren procedencia explícita. Lanza ValueError
    ante valores incompatibles; no modifica el diccionario recibido.
    """
    from .preparacion import validar_preparacion

    if "preparacion_imagen" in perfil:
        validar_preparacion(perfil["preparacion_imagen"])
    if perfil.get("film_format") not in FORMATOS:
        raise ValueError("Formato de película desconocido")
    extra = set(perfil.get("settings", {})) - set(PREDETERMINADOS)
    if extra:
        raise ValueError(f"Ajustes desconocidos: {sorted(extra)}")
    ajustes = {**PREDETERMINADOS, **perfil.get("settings", {})}
    if ajustes["model"] not in ["translation", "rigid-auto", "physical-auto"]:
        raise ValueError("Modelo no admitido")
    for clave, valor in ajustes.items():
        if clave not in ["model", "content_roi", "partial_enabled"] and (
            not isinstance(valor, (int, float)) or not math.isfinite(valor) or valor <= 0
        ):
            raise ValueError(f"Ajuste inválido: {clave}")
    if not isinstance(ajustes["partial_enabled"], bool):
        raise ValueError("La activación de recuperación parcial debe ser un valor lógico")
    for clave in ["edge_search_px", "segment_failure_run", "segment_jump_run"]:
        if ajustes[clave] != int(ajustes[clave]):
            raise ValueError(f"{clave} debe ser un número entero")
    if ajustes["max_width"] != int(ajustes["max_width"]):
        raise ValueError("El ancho de análisis debe ser un número entero")
    if ajustes["rotation_min_anchors"] < 3:
        raise ValueError("La rotación necesita al menos tres referencias físicas")
    for clave in [
        "template_score_min",
        "peak_gap_min",
        "ecc_min",
        "partial_score_min",
        "edge_score_min",
    ]:
        if ajustes[clave] >= 1:
            raise ValueError(f"{clave} debe ser menor que 1")
    if len(ajustes["content_roi"]) != 4:
        raise ValueError("Zona de contenido inválida")
    x0, y0, x1, y1 = ajustes["content_roi"]
    if not (0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1):
        raise ValueError("Zona de contenido inválida")
    if not 200 <= ajustes["max_width"] <= 4000:
        raise ValueError("Ancho de análisis inválido")
    referencias = perfil.get("anchors", [])
    if not referencias:
        raise ValueError("Hace falta al menos una zona de referencia física")
    etiquetas = []
    for a in referencias:
        tipo = a.get("kind", "perforation")
        if tipo not in ["perforation", "film_edge", "physical_patch"]:
            raise ValueError("Tipo de referencia desconocido")
        if tipo != "perforation" and not a.get("physical_verified", False):
            raise ValueError("Las referencias adicionales requieren verificación física explícita")
        if tipo == "film_edge" and a.get("normal_axis") not in ["x", "y"]:
            raise ValueError("El borde de película debe declarar su eje normal observable")
        if tipo == "film_edge" and "template_roi" in a:
            raise ValueError(
                "Los bordes de película usan toda la zona de búsqueda para su perfil unidimensional"
            )
        if a.get("polarity", "bright") not in ["bright", "dark"]:
            raise ValueError("La polaridad de referencia debe ser clara u oscura")
        if not isinstance(a.get("search_halo", False), bool):
            raise ValueError("La ampliación de búsqueda debe ser un valor lógico")
        x0, y0, x1, y1 = a["roi"]
        if not (0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1):
            raise ValueError("La zona debe usar coordenadas normalizadas [x0,y0,x1,y1]")
        if "search_roi" in a:
            x0, y0, x1, y1 = a["search_roi"]
            if not (0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1):
                raise ValueError(
                    "La zona de búsqueda debe usar coordenadas normalizadas [x0,y0,x1,y1]"
                )
        etiquetas.append(a["id"])
    if len(set(etiquetas)) != len(etiquetas):
        raise ValueError("Los identificadores de referencia deben ser únicos")
    # Las dimensiones físicas requieren procedencia; no se supone un tamaño Super 8 universal.
    referencias_fisicas = perfil.get("physical", {})
    if referencias_fisicas.get("perforation_mm") and not referencias_fisicas.get("source"):
        raise ValueError("Las dimensiones físicas requieren una fuente")
    if referencias_fisicas.get("perforation_mm") and (
        len(referencias_fisicas["perforation_mm"]) != 2
        or min(referencias_fisicas["perforation_mm"]) <= 0
    ):
        raise ValueError("Dimensiones físicas inválidas")
    captura = perfil.get("capture", {})
    if captura.get("film_axis", "y") not in ["x", "y"]:
        raise ValueError("El eje de película debe ser x o y")
    if captura.get("pixels_per_mm") is not None and captura["pixels_per_mm"] <= 0:
        raise ValueError("La escala de píxel debe ser positiva")
    perfil = {**perfil, "settings": ajustes}
    return perfil
