"""Calibración y localización de referencias físicas con rechazo de ambigüedad.

Una referencia combina un ancla (geometría y ajustes) y una plantilla de
intensidad. Las observaciones devuelven valid, reason y, cuando corresponde,
centros medidos. Un fallo de localización conserva su causa para la revisión.
"""

import cv2
import numpy as np


def region_pixeles(roi, dimensiones):
    """Convierte [x0, y0, x1, y1] normalizado a píxeles de (alto, ancho)."""
    h, w = dimensiones
    return [round(v * s) for v, s in zip(roi, [w, h, w, h])]


def bordes(g):
    """Calcula la magnitud del gradiente sobre luminancia suavizada."""
    suavizado = cv2.GaussianBlur(g, (3, 3), 0.7)
    dx = cv2.Sobel(suavizado, cv2.CV_32F, 1, 0, ksize=3)
    dy = cv2.Sobel(suavizado, cv2.CV_32F, 0, 1, ksize=3)
    return cv2.magnitude(dx, dy)


def dimensiones_esquinas(w, h, ancla, fraccion=0.42):
    """Da contexto a curvas estrechas sin solapar las dos esquinas visibles."""
    cw = max(12, int(w * fraccion) if fraccion == 0.5 else round(w * fraccion))
    ch = max(12, int(h * fraccion) if fraccion == 0.5 else round(h * fraccion))
    lado = ancla.get("clipped_side")
    if ancla.get("partial_calibration"):
        if lado in ("left", "right"):
            cw = min(w, max(cw, 24))
        elif lado in ("top", "bottom"):
            ch = min(h, max(ch, 24))
    return cw, ch


def preparar_referencia(plantilla_referencia, ancla):
    """Precalcula bordes y esquinas reutilizables por los trabajadores.

    Devuelve una copia del ancla con datos privados de cálculo. Conserva
    la plantilla recibida y prepara alternativas sin solapamiento para
    recuperar esquinas afectadas por arañazos o cambios en el entorno.
    """
    preparado = {**ancla, "_template_edges": bordes(plantilla_referencia)}
    if ancla.get("kind", "perforation") == "perforation":
        if ancla.get("contour_refinement_schema") == 1:
            x, y, _, _ = ancla["box"]
            sx, sy, sw, sh = ancla["seed_box"]
            plantilla_referencia = plantilla_referencia[
                sy - y : sy - y + sh, sx - x : sx - x + sw
            ].copy()
            ancla = {**ancla, "box": ancla["seed_box"], "center": [sx + sw / 2, sy + sh / 2]}
        h, w = plantilla_referencia.shape
        cw, ch = dimensiones_esquinas(w, h, ancla)
        x, y, _, _ = ancla["box"]
        partes = []
        for nombre, ox, oy in [
            ("tl", 0, 0),
            ("tr", w - cw, 0),
            ("bl", 0, h - ch),
            ("br", w - cw, h - ch),
        ]:
            plantilla = plantilla_referencia[oy : oy + ch, ox : ox + cw].copy()
            suborden = {
                **ancla,
                "perforation_center": ancla.get("perforation_center", ancla["center"]),
                "box": [x + ox, y + oy, cw, ch],
                "center": [x + ox + cw / 2, y + oy + ch / 2],
                "_template_edges": bordes(plantilla),
            }
            if nombre in ancla.get("visible_corners", ["tl", "tr", "bl", "br"]):
                partes.append((nombre, plantilla, suborden))
        preparado["_prepared_parts"] = partes
        # Una segunda plantilla, sin solapamiento, puede conservar una esquina intacta
        # cuando un arañazo o un entorno cambiante domina la región más pequeña.
        cw, ch = dimensiones_esquinas(w, h, ancla, 0.5)
        alternativas = {}
        for nombre, ox, oy in [
            ("tl", 0, 0),
            ("tr", w - cw, 0),
            ("bl", 0, h - ch),
            ("br", w - cw, h - ch),
        ]:
            if nombre not in ancla.get("visible_corners", ["tl", "tr", "bl", "br"]):
                continue
            plantilla = plantilla_referencia[oy : oy + ch, ox : ox + cw].copy()
            suborden = {
                **ancla,
                "perforation_center": ancla.get("perforation_center", ancla["center"]),
                "box": [x + ox, y + oy, cw, ch],
                "center": [x + ox + cw / 2, y + oy + ch / 2],
                "_template_edges": bordes(plantilla),
            }
            alternativas[nombre] = (plantilla, suborden)
        preparado["_geometry_alternatives"] = alternativas
    return preparado


def calibrar_referencia(g, ancla):
    """Devuelve el ancla calibrada y su plantilla a partir de la referencia.

    Busca una perforación estable en varios umbrales dentro de roi. Si no
    hay una completa, intenta calibrar la parte visible. Las referencias
    de otro tipo se delegan a referencias_fisicas. Rechaza contraste
    insuficiente y varias perforaciones indistinguibles en una misma zona.
    """
    if ancla.get("kind", "perforation") != "perforation":
        from .referencias_fisicas import calibrar_referencia_fisica

        return calibrar_referencia_fisica(g, ancla)
    if ancla.get("polarity", "bright") == "dark":
        g = 1 - g
    x0, y0, x1, y1 = region_pixeles(ancla["roi"], g.shape)
    roi = g[y0:y1, x0:x1]
    lo, hi = np.percentile(roi, [5, 99.8])
    grupos = []
    if hi - lo < 0.05:
        raise ValueError(f"{ancla['id']}: contraste insuficiente")
    # El soporte transparente puede superar los umbrales bajos junto con el hueco.
    # Incluir umbrales altos manteniendo la exigencia de tres niveles distintos.
    for fraccion in (0.35, 0.5, 0.65, 0.8, 0.85, 0.9, 0.95):
        binaria = np.uint8(roi > lo + fraccion * (hi - lo)) * 255
        contornos, _ = cv2.findContours(binaria, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        for c in contornos:
            x, y, w, h = cv2.boundingRect(c)
            area = cv2.contourArea(c)
            if x < 3 or y < 3 or x + w > roi.shape[1] - 3 or y + h > roi.shape[0] - 3:
                continue
            if min(w, h) < 12 or not 0.15 < w / h < 6 or area / (w * h) < 0.72:
                continue
            if area < 0.002 * roi.size or area > 0.6 * roi.size:
                continue
            centro = np.array([x + w / 2 + x0, y + h / 2 + y0])
            limites = [x + x0, y + y0, w, h]
            grupo = next(
                (p for p in grupos if np.linalg.norm(p[0]["center"] - centro) < 0.15 * min(w, h)),
                None,
            )
            elemento = {"center": centro, "bbox": limites, "level": fraccion}
            if grupo is None:
                grupos.append([elemento])
            else:
                grupo.append(elemento)
    grupos = [p for p in grupos if len(set(i["level"] for i in p)) >= 3]
    if not grupos:
        return calibrar_perforacion_recortada(g, ancla)
    if len(grupos) != 1:
        raise ValueError(
            f"{ancla['id']}: {len(grupos)} perforaciones completas inequívocas; elige otra referencia o una zona más estrecha"
        )
    grupo = grupos[0]
    limites = np.median([p["bbox"] for p in grupo], axis=0).astype(int)
    x, y, w, h = limites
    margen = max(4, round(min(w, h) * 0.08))
    tx = max(x0, x - margen)
    ty = max(y0, y - margen)
    ex = min(x1, x + w + margen)
    ey = min(y1, y + h + margen)
    plantilla = g[ty:ey, tx:ex].copy()
    return {
        **ancla,
        "box": [int(v) for v in [tx, ty, ex - tx, ey - ty]],
        "center": np.median([p["center"] for p in grupo], axis=0).tolist(),
        "hole_size": [int(w), int(h)],
    }, plantilla


def lado_recortado(x, y, w, h, dimensiones):
    """Devuelve el único borde del sensor que corta la región, o None."""
    H, W = dimensiones
    lados = [
        lado
        for lado, toca in [
            ("left", x < 4),
            ("top", y < 4),
            ("right", x + w > W - 4),
            ("bottom", y + h > H - 4),
        ]
        if toca
    ]
    return lados[0] if len(lados) == 1 else None


def lados_recortados(x, y, w, h, dimensiones):
    """Enumera los bordes del sensor que toca una región [x, y, ancho, alto]."""
    H, W = dimensiones
    return [
        lado
        for lado, toca in [
            ("left", x < 4),
            ("top", y < 4),
            ("right", x + w > W - 4),
            ("bottom", y + h > H - 4),
        ]
        if toca
    ]


def lados_ancla(ancla):
    """Obtiene los lados recortados de las dos representaciones de calibración."""
    return ancla.get("clipped_sides") or (
        [ancla["clipped_side"]] if ancla.get("clipped_side") else []
    )


def calibrar_perforacion_recortada(g, ancla):
    """Calibra la parte visible excluyendo el borde fijo del sensor.

    La luminancia g ya debe tener polaridad clara. El centro guardado es
    una referencia de la plantilla visible; no estima el centro ausente
    de la perforación completa. Rechaza geometría ambigua o insuficiente.
    """
    x0, y0, x1, y1 = region_pixeles(ancla["roi"], g.shape)
    roi = g[y0:y1, x0:x1]
    lo, hi = np.percentile(roi, [5, 99.8])
    grupos = []
    # El soporte translúcido puede seguir unido al hueco hasta niveles altos.
    # También las parciales deben demostrar estabilidad en tres umbrales.
    for nivel in (0.35, 0.5, 0.65, 0.7, 0.75, 0.8, 0.825, 0.85, 0.875, 0.9, 0.925, 0.95):
        contornos, _ = cv2.findContours(
            np.uint8(roi > lo + nivel * (hi - lo)) * 255, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE
        )
        for c in contornos:
            x, y, w, h = cv2.boundingRect(c)
            lado = lado_recortado(x + x0, y + y0, w, h, g.shape)
            if (
                lado is None
                or min(w, h) < 16
                or not 0.2 < w / h < 5
                or cv2.contourArea(c) < 0.75 * w * h
            ):
                continue
            # El límite de la zona del operador no demuestra un recorte por el sensor.
            if (
                (lado != "left" and x < 3)
                or (lado != "top" and y < 3)
                or (lado != "right" and x + w > roi.shape[1] - 3)
                or (lado != "bottom" and y + h > roi.shape[0] - 3)
            ):
                continue
            if w * h > 0.6 * roi.size:
                continue
            margen = max(6, round(min(w, h) * 0.08))
            X = x + x0
            Y = y + y0
            tx = max(x0, X - margen)
            ty = max(y0, Y - margen)
            ex = min(x1, X + w + margen)
            ey = min(y1, Y + h + margen)
            # Excluir el borde del sensor y conservar ambas esquinas del lado opuesto.
            # Un margen basta: quitar una fracción del hueco descarta medias
            # perforaciones estrechas que aún tienen contorno físico útil.
            if lado == "left":
                tx = X + margen
            elif lado == "right":
                ex = X + w - margen
            elif lado == "top":
                ty = Y + margen
            else:
                ey = Y + h - margen
            H, W = g.shape
            # Conservar las esquinas físicas cuando solo el margen circundante
            # alcanza otro borde del sensor. Ese borde fijo debe quedar fuera.
            if lado != "left":
                tx = max(tx, 3)
            if lado != "top":
                ty = max(ty, 3)
            if lado != "right":
                ex = min(ex, W - 3)
            if lado != "bottom":
                ey = min(ey, H - 3)
            # El eje recortado puede tener menos de 24 píxeles útiles.
            # La comprobación de gradientes posterior exige ambos ejes.
            if min(ex - tx, ey - ty) < 16:
                continue
            # Ambos bordes perpendiculares deben separar el hueco claro del soporte oscuro.
            if lado in ("left", "right"):
                interior = g[Y + margen : Y + h - margen, tx + margen : ex - margen]
                exteriores = [
                    g[ty:Y, tx + margen : ex - margen],
                    g[Y + h : ey, tx + margen : ex - margen],
                ]
            else:
                interior = g[ty + margen : ey - margen, X + margen : X + w - margen]
                exteriores = [
                    g[ty + margen : ey - margen, tx:X],
                    g[ty + margen : ey - margen, X + w : ex],
                ]
            if not interior.size or any(
                not p.size or np.median(interior) - np.median(p) < 0.04 for p in exteriores
            ):
                continue
            centro = np.array([X + w / 2, Y + h / 2])
            grupo = next(
                (
                    p
                    for p in grupos
                    if p[0]["side"] == lado
                    and np.linalg.norm(p[0]["center"] - centro) < 0.15 * min(w, h)
                ),
                None,
            )
            elemento = {
                "side": lado,
                "center": centro,
                "box": [tx, ty, ex, ey],
                "visible_box": [X, Y, w, h],
                "size": [w, h],
                "level": nivel,
            }
            if grupo is None:
                grupos.append([elemento])
            else:
                grupo.append(elemento)
    grupos = [p for p in grupos if len({e["level"] for e in p}) >= 3]
    if not grupos:
        from .esquinas_recortadas import calibrar_esquina_sensor

        return calibrar_esquina_sensor(g, ancla)
    if len(grupos) != 1:
        raise ValueError(
            f"{ancla['id']}: no hay una perforación inequívoca con dos esquinas visibles; amplía la zona o elige otra referencia"
        )
    grupo = grupos[0]
    lado = grupo[0]["side"]
    tx, ty, ex, ey = np.median([p["box"] for p in grupo], axis=0).astype(int)
    esquinas = {
        "left": ["tr", "br"],
        "right": ["tl", "bl"],
        "top": ["bl", "br"],
        "bottom": ["tl", "tr"],
    }[lado]
    plantilla = g[ty:ey, tx:ex].copy()
    h, w = plantilla.shape
    cw, ch = dimensiones_esquinas(w, h, {"partial_calibration": True, "clipped_side": lado})
    for nombre, ox, oy in [
        ("tl", 0, 0),
        ("tr", w - cw, 0),
        ("bl", 0, h - ch),
        ("br", w - cw, h - ch),
    ]:
        if nombre not in esquinas:
            continue
        parte = plantilla[oy : oy + ch, ox : ox + cw]
        dx = cv2.Sobel(parte, cv2.CV_32F, 1, 0)
        dy = cv2.Sobel(parte, cv2.CV_32F, 0, 1)
        valores = np.linalg.eigvalsh(
            [[np.mean(dx * dx), np.mean(dx * dy)], [np.mean(dx * dy), np.mean(dy * dy)]]
        )
        if parte.std() < 0.015 or valores[0] < 0.01 * valores[1]:
            raise ValueError(f"{ancla['id']}: hacen falta dos esquinas que observen ambos ejes")
    informacion = {
        **ancla,
        "box": [int(tx), int(ty), int(ex - tx), int(ey - ty)],
        "center": [float((tx + ex) / 2), float((ty + ey) / 2)],
        "hole_size": np.median([p["size"] for p in grupo], axis=0).astype(int).tolist(),
        "visible_hole_box": np.median([p["visible_box"] for p in grupo], axis=0)
        .astype(int)
        .tolist(),
        "partial_calibration": True,
        "clipped_side": lado,
        "visible_corners": esquinas,
    }
    return informacion, plantilla


def localizar_completa(actual, plantilla, ancla, ajustes):
    """Localiza una plantilla mediante correlación, refinamiento e ida y vuelta.

    Devuelve una observación con valid y reason. Solo incluye una medida
    aceptable cuando supera los límites de puntuación, ambigüedad,
    refinamiento y coherencia de ida y vuelta definidos en ajustes.
    """
    if ancla.get("polarity", "bright") == "dark":
        actual = 1 - actual
    x0, y0, x1, y1 = region_pixeles(ancla.get("search_roi", ancla["roi"]), actual.shape)
    centro_zona = [x0, y0, x1, y1]
    th, tw = plantilla.shape
    halo = ancla.get("search_halo", False)
    if halo:
        # La zona limita los centros físicos admisibles, no toda la plantilla.
        # Incluir contexto evita cortar una perforación completa en el límite de la zona.
        h, w = actual.shape
        hx = (tw + 1) // 2 + 2
        hy = (th + 1) // 2 + 2
        x0 = max(0, x0 - hx)
        x1 = min(w, x1 + hx)
        y0 = max(0, y0 - hy)
        y1 = min(h, y1 + hy)
    busqueda = actual[y0:y1, x0:x1]
    if busqueda.shape[0] < th or busqueda.shape[1] < tw:
        return {"valid": False, "reason": "roi_too_small"}
    a = bordes(busqueda)
    b = ancla["_template_edges"] if "_template_edges" in ancla else bordes(plantilla)
    puntuaciones = cv2.matchTemplate(a, b, cv2.TM_CCORR_NORMED)
    if halo:
        cx, cy = ancla.get("perforation_center", ancla["center"])
        rx, ry, _, _ = ancla["box"]
        xs = x0 + np.arange(puntuaciones.shape[1]) + cx - rx
        ys = y0 + np.arange(puntuaciones.shape[0]) + cy - ry
        puntuaciones[:, (xs < centro_zona[0]) | (xs >= centro_zona[2])] = -1
        puntuaciones[(ys < centro_zona[1]) | (ys >= centro_zona[3]), :] = -1
        if "_motion_limit_px" in ancla:
            fuera = (xs[None, :] - cx) ** 2 + (ys[:, None] - cy) ** 2 > ancla[
                "_motion_limit_px"
            ] ** 2
            puntuaciones[fuera] = -1
    # La correlación normalizada no está definida en ventanas uniformes; el ruido
    # numérico no debe convertirlas en coincidencias físicas perfectas.
    energia = cv2.boxFilter(a * a, -1, (tw, th), normalize=False, anchor=(0, 0))[
        : puntuaciones.shape[0], : puntuaciones.shape[1]
    ]
    puntuaciones[energia < max(1e-8, float(np.sum(b * b)) * 0.01)] = -1
    _, mejor, _, xy = cv2.minMaxLoc(puntuaciones)
    px, py = xy
    otra = puntuaciones.copy()
    radio = max(3, round(min(tw, th) * 0.3))
    otra[max(0, py - radio) : py + radio + 1, max(0, px - radio) : px + radio + 1] = -1
    segundo = float(otra.max())
    separacion = float(mejor - segundo)
    resultado = {"template_score": float(mejor), "peak_gap": separacion, "valid": False}
    if halo:
        resultado.update(
            search_halo=True, search_window=[x0, y0, x1, y1], allowed_center_roi=centro_zona
        )
    if mejor < ajustes["template_score_min"]:
        return {**resultado, "reason": "weak_physical_match"}
    if separacion < ajustes["peak_gap_min"]:
        return {**resultado, "reason": "ambiguous_physical_match"}
    if px == 0 or py == 0 or px == puntuaciones.shape[1] - 1 or py == puntuaciones.shape[0] - 1:
        return {**resultado, "reason": "search_boundary"}
    candidata = busqueda[py : py + th, px : px + tw].copy()
    referencia_ecc = b if ancla.get("_refinement_edges") else plantilla
    candidata_ecc = bordes(candidata) if ancla.get("_refinement_edges") else candidata
    try:
        cc, M = cv2.findTransformECC(
            referencia_ecc,
            candidata_ecc,
            np.eye(2, 3, dtype=np.float32),
            cv2.MOTION_TRANSLATION,
            (cv2.TERM_CRITERIA_COUNT | cv2.TERM_CRITERIA_EPS, 50, 1e-5),
            None,
            3,
        )
        inverso, R = cv2.findTransformECC(
            candidata_ecc,
            referencia_ecc,
            np.eye(2, 3, dtype=np.float32),
            cv2.MOTION_TRANSLATION,
            (cv2.TERM_CRITERIA_COUNT | cv2.TERM_CRITERIA_EPS, 50, 1e-5),
            None,
            3,
        )
    except cv2.error:
        return {**resultado, "reason": "ecc_failed"}
    if (
        not np.isfinite(cc)
        or not np.isfinite(inverso)
        or not np.all(np.isfinite(M))
        or not np.all(np.isfinite(R))
    ):
        return {**resultado, "reason": "nonfinite_refinement"}
    ida_vuelta = float(np.linalg.norm(M[:, 2] + R[:, 2]))
    refx, refy, _, _ = ancla["box"]
    desplazamiento = np.array([x0 + px - refx, y0 + py - refy]) + M[:, 2]
    resultado.update(
        ecc=float(cc),
        roundtrip_px=ida_vuelta,
        current_center=(np.array(ancla["center"]) + desplazamiento).tolist(),
        reference_center=ancla["center"],
        displacement=desplazamiento.tolist(),
    )
    if not np.all(np.isfinite(desplazamiento)) or np.linalg.norm(M[:, 2]) > 4:
        return {**resultado, "reason": "ecc_unstable"}
    if halo:
        referencias_fisicas = (
            np.asarray(ancla.get("perforation_center", ancla["center"])) + desplazamiento
        )
        if not (
            centro_zona[0] <= referencias_fisicas[0] < centro_zona[2]
            and centro_zona[1] <= referencias_fisicas[1] < centro_zona[3]
        ):
            return {**resultado, "reason": "refined_center_outside_roi"}
    if min(cc, inverso) < ajustes["ecc_min"] or ida_vuelta > ajustes["roundtrip_max_px"]:
        return {**resultado, "reason": "refinement_disagrees"}
    resultado.update(valid=True, reason="ok", quality=float(min(mejor, cc, inverso)))
    if ancla.get("_refinement_edges"):
        resultado["refinement_source"] = "physical_edges"
    return resultado


def localizar_parte_fisica(actual, plantilla, ancla, ajustes):
    """Localiza una parte y, si procede, recupera saltos dentro de los límites.

    Una zona de búsqueda explícita limita la recuperación. El resultado
    conserva el motivo inicial si se logra recuperar una referencia perdida.
    """
    resultado = localizar_completa(actual, plantilla, ancla, ajustes)
    if not resultado["valid"] and resultado["reason"] in (
        "ecc_failed",
        "ecc_unstable",
        "refinement_disagrees",
    ):
        alternativa = localizar_completa(
            actual, plantilla, {**ancla, "_refinement_edges": True}, ajustes
        )
        if alternativa["valid"]:
            alternativa["intensity_failure"] = resultado["reason"]
            return alternativa
    if not resultado["valid"] and "search_roi" not in ancla:
        # Un salto de transporte puede sacar una perforación visible de la zona
        # inicial propuesta. Buscar dentro de los límites de captura conservando
        # los controles de pico único, refinamiento y centro físico al recuperarla.
        h, w = actual.shape
        radio = ajustes["max_translation_fraction"] * np.hypot(h, w)
        cx, cy = ancla.get("perforation_center", ancla["center"])
        zona = [
            max(0, (cx - radio) / w),
            max(0, (cy - radio) / h),
            min(1, (cx + radio) / w),
            min(1, (cy + radio) / h),
        ]
        ampliada = {**ancla, "search_roi": zona, "search_halo": True, "_motion_limit_px": radio}
        recuperada = localizar_parte_fisica(actual, plantilla, ampliada, ajustes)
        if recuperada["valid"]:
            recuperada["search_recovery"] = "capture_motion_limits"
            recuperada["initial_failure"] = resultado["reason"]
            return recuperada
    return resultado


def localizar(actual, plantilla, ancla, ajustes):
    """Localiza un ancla y añade evidencia local para el modelo físico automático.

    Recibe imagen actual, plantilla calibrada, ancla y ajustes del perfil.
    Devuelve la observación completa, incluidas las esquinas observables
    cuando se solicita physical-auto. Las partes solapadas no cuentan
    como referencias físicas independientes.
    """
    resultado = localizar_referencia(actual, plantilla, ancla, ajustes)
    if (
        ajustes.get("model") == "physical-auto"
        and ancla.get("kind", "perforation") == "perforation"
    ):
        preparado = ancla if "_prepared_parts" in ancla else preparar_referencia(plantilla, ancla)
        estricto = {
            **ajustes,
            "template_score_min": ajustes["partial_score_min"],
            "peak_gap_min": max(ajustes["peak_gap_min"], 0.05),
            "ecc_min": max(ajustes["ecc_min"], 0.88),
        }
        puntos = []
        for nombre, parte, suborden in preparado["_prepared_parts"]:
            dx = cv2.Sobel(parte, cv2.CV_32F, 1, 0)
            dy = cv2.Sobel(parte, cv2.CV_32F, 0, 1)
            valores = np.linalg.eigvalsh(
                [[np.mean(dx * dx), np.mean(dx * dy)], [np.mean(dx * dy), np.mean(dy * dy)]]
            )
            if parte.std() < 0.015 or valores[0] < 0.01 * valores[1]:
                continue
            observacion = localizar_parte_fisica(actual, parte, suborden, estricto)
            if not observacion["valid"]:
                alternativa, orden = preparado["_geometry_alternatives"][nombre]
                recuperada = localizar_parte_fisica(actual, alternativa, orden, estricto)
                if recuperada["valid"]:
                    observacion = {**recuperada, "corner_fraction": 0.5}
            puntos.append({"corner": nombre, **observacion})
        if resultado["valid"] and not any(p["valid"] for p in puntos):
            # Contar una sola vez la región física completa si ninguna de sus partes
            # es utilizable. El solapamiento entre región y partes no añade votos.
            puntos.append(
                {
                    "corner": "whole",
                    "valid": True,
                    "quality": resultado["quality"],
                    "reference_center": resultado["reference_center"],
                    "current_center": resultado["current_center"],
                    "measurement_source": "full_physical_template",
                }
            )
        resultado["landmarks"] = puntos
    return resultado


def localizar_referencia(actual, plantilla, ancla, ajustes):
    """Selecciona el detector de borde, contorno o plantilla según el ancla.

    Si falla la plantilla completa de una perforación, intenta recuperar
    la parte física visible. Devuelve el fallo explícito si no hay evidencia.
    """
    tipo = ancla.get("kind", "perforation")
    if tipo == "film_edge":
        from .referencias_fisicas import localizar_borde

        return localizar_borde(actual, plantilla, ancla, ajustes)
    if tipo == "perforation" and ancla.get("contour_refinement_schema") == 1:
        from .contorno_perforacion import localizar_con_contorno

        return localizar_con_contorno(actual, plantilla, ancla, ajustes)
    refinador = (
        localizar_parte_fisica
        if ajustes.get("model") == "physical-auto" and tipo == "perforation"
        else localizar_completa
    )
    completo = refinador(actual, plantilla, ancla, ajustes)
    completo["mode"] = "full_template"
    if ancla.get("partial_calibration"):
        completo.update(mode="calibrated_partial", rotation_eligible=False)
    if completo["valid"] or tipo != "perforation" or not ajustes.get("partial_enabled", True):
        return completo
    recuperado = localizar_parcial(actual, plantilla, ancla, ajustes)
    recuperado["full_failure"] = completo["reason"]
    return recuperado if recuperado["valid"] else {**completo, "partial_attempt": recuperado}


def localizar_parcial(actual, plantilla_referencia, ancla, ajustes):
    """Busca consenso entre esquinas visibles cuando falla la plantilla completa."""
    h, w = plantilla_referencia.shape
    cw, ch = dimensiones_esquinas(w, h, ancla)
    x, y, _, _ = ancla["box"]
    partes = []
    estricto = {
        **ajustes,
        "template_score_min": ajustes["partial_score_min"],
        "peak_gap_min": max(ajustes["peak_gap_min"], 0.05),
        "ecc_min": max(ajustes["ecc_min"], 0.88),
    }
    if "_prepared_parts" in ancla:
        for nombre, plantilla, suborden in ancla["_prepared_parts"]:
            partes.append(
                {"corner": nombre, **localizar_completa(actual, plantilla, suborden, estricto)}
            )
    else:
        for nombre, ox, oy in [
            ("tl", 0, 0),
            ("tr", w - cw, 0),
            ("bl", 0, h - ch),
            ("br", w - cw, h - ch),
        ]:
            if nombre not in ancla.get("visible_corners", ["tl", "tr", "bl", "br"]):
                continue
            plantilla = plantilla_referencia[oy : oy + ch, ox : ox + cw].copy()
            suborden = {
                **ancla,
                "perforation_center": ancla.get("perforation_center", ancla["center"]),
                "box": [x + ox, y + oy, cw, ch],
                "center": [x + ox + cw / 2, y + oy + ch / 2],
            }
            observacion = localizar_completa(actual, plantilla, suborden, estricto)
            partes.append({"corner": nombre, **observacion})
    buenos = [p for p in partes if p["valid"]]
    resultado = {"valid": False, "reason": "partial_insufficient_evidence", "parts": partes}
    if len(buenos) < 2:
        return resultado
    desplazamientos = np.array([p["displacement"] for p in buenos])
    tolerancia = ajustes["partial_consensus_px"]
    soporte = (
        np.linalg.norm(desplazamientos[:, None] - desplazamientos[None, :], axis=2) < tolerancia
    )
    elegido = soporte[np.argmax(soporte.sum(1))]
    if elegido.sum() < 2 or (len(buenos) > 2 and elegido.sum() <= len(buenos) / 2):
        return {**resultado, "reason": "partial_corners_disagree"}
    seleccionados = [p for p, conservar in zip(buenos, elegido) if conservar]
    # Dos esquinas deben abarcar una parte significativa de la plantilla original.
    puntos = np.array([p["reference_center"] for p in seleccionados])
    if np.linalg.norm(np.ptp(puntos, axis=0)) < 0.4 * min(w, h):
        return resultado
    desplazamiento = np.median(desplazamientos[elegido], axis=0)
    return {
        **resultado,
        "valid": True,
        "reason": "partial_corner_consensus",
        "mode": "partial",
        "reference_center": ancla["center"],
        "current_center": (np.array(ancla["center"]) + desplazamiento).tolist(),
        "displacement": desplazamiento.tolist(),
        "quality": float(min(p["quality"] for p in seleccionados)),
        "supporting_corners": [p["corner"] for p in seleccionados],
        "rotation_eligible": False,
    }
