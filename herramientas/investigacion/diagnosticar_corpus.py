"""Diagnóstico independiente de 48 cuadros, sin modificar el motor.

Las bandas de inspección se anotan en coordenadas originales desde imágenes;
no se obtienen de plantillas, correlaciones ni resultados del motor.
"""

import argparse
import json
from pathlib import Path

import numpy as np
import rawpy
from PIL import Image, ImageDraw

from bisagra.entrada_salida import guardar_json_atomico, huella_archivo, huella_datos

RAIZ = Path(__file__).resolve().parents[2]
CORPUS = RAIZ / "results/corpus_estabilizacion_v1"
SALIDA = CORPUS / "diagnostico_48"
IDS = ("C023", "C061", "C038", "C077")


def bandas_anotadas():
    """Anotación espacial de esta evaluación; nunca configuración del motor.

    Coordenadas originales leídas en las referencias con retícula, antes de
    medir. x0,y0,x1,y1; eje de transición; signo oscuro->claro o claro->oscuro.
    """
    return {
        "C023": [
            ("superior_izquierda", "x", [3750, 40, 4020, 240], 1),
            ("superior_inferior", "y", [3960, 260, 4040, 490], -1),
            ("inferior_izquierda", "x", [3780, 2800, 4040, 3000], 1),
            ("inferior_superior", "y", [3970, 2520, 4040, 2820], 1),
        ],
        "C061": [
            ("superior_izquierda", "x", [1300, 25, 1540, 100], 1),
            ("superior_derecha", "x", [2120, 25, 2380, 100], -1),
            ("superior_inferior", "y", [1600, 80, 2100, 300], -1),
            ("inferior_izquierda", "x", [1300, 2600, 1550, 2820], 1),
            ("inferior_derecha", "x", [2120, 2600, 2380, 2820], -1),
            ("inferior_superior", "y", [1600, 2400, 2100, 2660], 1),
            ("inferior_inferior", "y", [1600, 2800, 2100, 3020], -1),
        ],
        "C077": [
            ("superior_izquierda", "x", [1050, 320, 1250, 520], 1),
            ("superior_derecha", "x", [1400, 320, 1580, 520], -1),
            ("superior_superior", "y", [1210, 160, 1400, 350], 1),
            ("superior_inferior", "y", [1210, 540, 1400, 740], -1),
            ("inferior_izquierda", "x", [1030, 1850, 1250, 2020], 1),
            ("inferior_derecha", "x", [1380, 1850, 1570, 2020], -1),
            ("inferior_superior", "y", [1210, 1670, 1390, 1870], 1),
            ("inferior_inferior", "y", [1210, 2050, 1390, 2250], -1),
        ],
        "C038": [],
    }


def fijar_anotaciones():
    if (SALIDA / "anotaciones.json").exists():
        raise FileExistsError("Las bandas de anotación ya están fijadas.")
    datos = seleccion_fija()
    anotacion = {
        "schema": 1,
        "selection_digest": datos["selection_digest"],
        "provenance": "Bandas trazadas por inspección visual de referencias nativas con retícula. Método asistido por perfiles; no clics manuales de precisión subpíxel ni verdad terreno certificada.",
        "coordinates": "Original: centro del promedio Bayer verde en (2*x+.5,2*y+.5); sin redimensionar para medir.",
        "method": {
            "level_fractions": [0.35, 0.5, 0.65],
            "scanlines": 9,
            "minimum_contrast": 0.05,
            "smoothing_native_pixels": [0.25, 0.5, 0.25],
            "annotation_floor_original_px": 2.0,
            "uncertainty": "Cota operativa: máximo de 2 px, dispersión entre niveles y dos veces residuo de recta. No intervalo estadístico calibrado.",
        },
        "bands": {
            c: [
                {"id": nombre, "axis": eje, "roi_original": roi, "direction": signo}
                for nombre, eje, roi, signo in bandas
            ]
            for c, bandas in bandas_anotadas().items()
        },
        "C038_policy": "Identidad y contorno no inequívocos en referencia 100; clasificar visibilidad de los 12 cuadros, sin fabricar puntos o pose de referencia.",
        "independence": "Sin localizar con plantillas, ECC, detectores de producción ni sus desplazamientos. Comparación con el motor solo después de guardar mediciones.",
    }
    anotacion["annotation_digest"] = huella_datos(anotacion)
    guardar_json_atomico(SALIDA / "anotaciones.json", anotacion)
    print("Bandas y método fijados antes de medir.")


def cruce_perfil(perfil, signo, fraccion):
    p = np.convolve(np.pad(perfil, (1, 1), mode="edge"), [0.25, 0.5, 0.25], mode="valid")
    n = max(3, len(p) // 8)
    izquierda = float(np.median(p[:n]))
    derecha = float(np.median(p[-n:]))
    contraste = (derecha - izquierda) * signo
    if contraste < 0.05:
        return None
    nivel = izquierda + fraccion * (derecha - izquierda)
    ids = np.flatnonzero((signo * (p[:-1] - nivel) <= 0) & (signo * (p[1:] - nivel) > 0))
    if not len(ids):
        return None
    # Cruces separados no se eligen por proximidad a la predicción del motor.
    if np.ptp(ids) > 3:
        return None
    valores = [i + (nivel - p[i]) / (p[i + 1] - p[i]) for i in ids]
    return float(np.median(valores))


def medir_banda(g, banda, config):
    x0, y0, x1, y1 = [int(round((v - 0.5) / 2)) for v in banda["roi_original"]]
    if banda["axis"] == "x":
        lineas = np.unique(np.rint(np.linspace(y0, y1 - 1, config["scanlines"])).astype(int))
        perfiles = [(2 * i + 0.5, g[i, x0:x1], 2 * x0 + 0.5) for i in lineas]
    else:
        lineas = np.unique(np.rint(np.linspace(x0, x1 - 1, config["scanlines"])).astype(int))
        perfiles = [(2 * i + 0.5, g[y0:y1, i], 2 * y0 + 0.5) for i in lineas]
    ajustes = []
    puntos = []
    for fraccion in config["level_fractions"]:
        muestras = []
        for tangente, p, origen in perfiles:
            cruce = cruce_perfil(p, banda["direction"], fraccion)
            if cruce is not None:
                muestras.append((tangente, origen + 2 * cruce))
        puntos.extend([{"level": fraccion, "tangent": t, "position": v} for t, v in muestras])
        if len(muestras) < 6:
            continue
        a = np.array(muestras)
        slopes = [
            (b[1] - v[1]) / (b[0] - v[0])
            for i, v in enumerate(a)
            for b in a[i + 1 :]
            if b[0] != v[0]
        ]
        pendiente = float(np.median(slopes))
        intercepto = float(np.median(a[:, 1] - pendiente * a[:, 0]))
        rms = float(np.sqrt(np.mean((a[:, 1] - pendiente * a[:, 0] - intercepto) ** 2)))
        ajustes.append(
            {
                "level": fraccion,
                "slope": pendiente,
                "intercept": intercepto,
                "rms": rms,
                "points": len(muestras),
            }
        )
    resultado = {**banda, "valid": False, "scan_points": puntos, "fits": ajustes}
    if len(ajustes) < 3:
        return {**resultado, "reason": "insufficient_unique_profile_crossings"}
    centro = float(np.mean([p[0] for p in perfiles]))
    posiciones = np.array([a["slope"] * centro + a["intercept"] for a in ajustes])
    pendiente = float(np.median([a["slope"] for a in ajustes]))
    intercepto = float(np.median([a["intercept"] for a in ajustes]))
    incertidumbre = max(
        config["annotation_floor_original_px"],
        float(np.ptp(posiciones) / 2),
        max(a["rms"] for a in ajustes) * 2,
    )
    return {
        **resultado,
        "valid": True,
        "reason": "three_levels_measured",
        "slope": pendiente,
        "intercept": intercepto,
        "position_at_band_center": float(np.median(posiciones)),
        "tangent_center": centro,
        "uncertainty_original_px": incertidumbre,
    }


def medir_independiente():
    if (SALIDA / "mediciones_independientes.json").exists():
        raise FileExistsError(
            "Las mediciones independientes ya están guardadas; no se reajustan bandas tras comparar."
        )
    seleccion = seleccion_fija()
    anotacion = json.loads((SALIDA / "anotaciones.json").read_text(encoding="utf-8"))
    copia = dict(anotacion)
    firma = copia.pop("annotation_digest")
    if (
        huella_datos(copia) != firma
        or anotacion["selection_digest"] != seleccion["selection_digest"]
    ):
        raise ValueError("Cambió la anotación o la selección.")
    capturas = []
    out = SALIDA / "laminas_bandas"
    out.mkdir(exist_ok=True)
    for c in seleccion["captures"]:
        mediciones = []
        for f in c["frames"]:
            g = leer_verde(c, f)
            bordes = [medir_banda(g, b, anotacion["method"]) for b in anotacion["bands"][c["id"]]]
            mediciones.append(
                {
                    "ordinal": f["ordinal"],
                    "source": f["source"],
                    "source_sha256": f["sha256"],
                    "edges": bordes,
                    "state": "profile_measurements"
                    if bordes
                    else "reference_identity_ambiguous_no_pose",
                }
            )
            if bordes:
                hoja = Image.new("RGB", (500 * 4, 260 * 2), "#202020")
                draw = ImageDraw.Draw(hoja)
                for j, b in enumerate(bordes):
                    x0, y0, x1, y1 = [int(round((v - 0.5) / 2)) for v in b["roi_original"]]
                    recorte = g[y0:y1, x0:x1]
                    lo, hi = np.percentile(recorte, [2, 98])
                    pic = Image.fromarray(
                        np.uint8(
                            np.clip((recorte - lo) / max(float(hi - lo), 0.001), 0, 1) ** 0.5 * 255
                        )
                    ).convert("RGB")
                    zoom = min(480 / pic.width, 210 / pic.height)
                    pic = pic.resize((round(pic.width * zoom), round(pic.height * zoom)))
                    dp = ImageDraw.Draw(pic)
                    if b["valid"]:
                        if b["axis"] == "x":
                            puntos = [
                                (
                                    (b["slope"] * (2 * y + 0.5) + b["intercept"] - (2 * x0 + 0.5))
                                    / 2
                                    * zoom,
                                    (y - y0) * zoom,
                                )
                                for y in (y0, y1 - 1)
                            ]
                        else:
                            puntos = [
                                (
                                    (x - x0) * zoom,
                                    (b["slope"] * (2 * x + 0.5) + b["intercept"] - (2 * y0 + 0.5))
                                    / 2
                                    * zoom,
                                )
                                for x in (x0, x1 - 1)
                            ]
                        dp.line(puntos, fill="#ff4040", width=2)
                    x = (j % 4) * 500
                    y = (j // 4) * 260
                    hoja.paste(pic, (x + 10, y + 40))
                    draw.text(
                        (x + 8, y + 6),
                        b["id"] + " " + ("OK" if b["valid"] else "SIN MEDIDA"),
                        fill="white",
                    )
                hoja.save(out / f"{c['id']}_{f['ordinal']:05d}.jpg", quality=94)
        capturas.append(
            {"id": c["id"], "reference_ordinal": c["reference_ordinal"], "frames": mediciones}
        )
        guardar_json_atomico(SALIDA / "mediciones_parciales.json", capturas)
        print(
            c["id"]
            + ": "
            + str(sum(sum(e["valid"] for e in f["edges"]) for f in mediciones))
            + " bandas medidas",
            flush=True,
        )
    resultado = {
        "selection_digest": seleccion["selection_digest"],
        "annotation_digest": anotacion["annotation_digest"],
        "method": "Bandas manuales + perfiles de intensidad + rectas robustas; sin estimadores del motor.",
        "not_absolute_motion_ground_truth": True,
        "captures": capturas,
    }
    resultado["measurement_digest"] = huella_datos(resultado)
    guardar_json_atomico(SALIDA / "mediciones_independientes.json", resultado)


def seleccion_fija():
    datos = json.loads((SALIDA / "seleccion.json").read_text(encoding="utf-8"))
    copia = dict(datos)
    firma = copia.pop("selection_digest")
    if huella_datos(copia) != firma:
        raise ValueError("Cambió la selección de 48 cuadros.")
    return datos


def leer_verde(captura, frame):
    path = Path(captura["folder"]) / frame["source"]["name"]
    s = path.stat()
    if (s.st_size, s.st_mtime_ns) != (
        frame["source"]["size"],
        frame["source"]["mtime_ns"],
    ) or huella_archivo(path) != frame["sha256"]:
        raise ValueError("Cambió un original seleccionado.")
    with rawpy.imread(str(path)) as raw:
        a = raw.raw_image_visible.astype(np.float32)
        pattern = raw.raw_pattern
        if pattern is None or pattern.shape != (2, 2):
            raise ValueError("Se requiere Bayer 2x2.")
        verdes = [
            (y, x) for y in range(2) for x in range(2) if raw.color_desc[pattern[y, x]] == ord("G")
        ]
        if len(verdes) != 2:
            raise ValueError("Se requieren dos sitios verdes.")
        planos = [
            (a[y::2, x::2] - raw.black_level_per_channel[pattern[y, x]])
            / (raw.white_level - raw.black_level_per_channel[pattern[y, x]])
            for y, x in verdes
        ]
        g = np.clip(np.mean(planos, axis=0), 0, 1)
    despues = path.stat()
    if (s.st_size, s.st_mtime_ns) != (despues.st_size, despues.st_mtime_ns):
        raise ValueError("El original cambió durante la lectura.")
    return g


def previsualizar_referencias():
    datos = seleccion_fija()
    out = SALIDA / "referencias"
    out.mkdir(exist_ok=True)
    for c in datos["captures"]:
        f = next(f for f in c["frames"] if f["ordinal"] == c["reference_ordinal"])
        g = leer_verde(c, f)
        # Sitios verdes promediados: centro (2*x+.5,2*y+.5) en el original.
        lo, hi = np.percentile(g, [0.5, 99.8])
        pic = np.uint8(np.clip((g - lo) / max(float(hi - lo), 0.001), 0, 1) ** 0.5 * 255)
        im = Image.fromarray(pic).convert("RGB")
        d = ImageDraw.Draw(im)
        for x in range(0, g.shape[1], 125):
            d.line([(x, 0), (x, g.shape[0] - 1)], fill="#553030")
            d.text((x + 2, 10), str(2 * x), fill="#ff9090")
        for y in range(0, g.shape[0], 125):
            d.line([(0, y), (g.shape[1] - 1, y)], fill="#553030")
            d.text((5, y + 2), str(2 * y), fill="#ff9090")
        im.save(out / f"{c['id']}_referencia.png")
        np.save(out / f"{c['id']}_verde.npy", g, allow_pickle=False)
    print("Referencias nativas guardadas para anotación de bandas físicas.")


def seleccionar():
    if (SALIDA / "seleccion.json").exists():
        raise FileExistsError("La selección ya está fijada; no se cambia tras medir.")
    corpus = json.loads((CORPUS / "corpus.json").read_text(encoding="utf-8"))
    elegidas = []
    for captura in corpus["captures"]:
        if captura["id"] not in IDS:
            continue
        if captura["split"] != "development":
            raise ValueError("El diagnóstico solo admite desarrollo.")
        indices = []
        for j, ventana in enumerate(captura["windows"], 1):
            inicio = ventana["start"]
            n = ventana["count"]
            if captura["id"] in ("C023", "C061"):
                filas = json.loads(
                    (CORPUS / "linea_base" / captura["id"] / f"ventana_{j}.json").read_text(
                        encoding="utf-8"
                    )
                )
                aceptadas = [r["ordinal"] for r in filas if r["status"] == "accepted"]
                rechazadas = [r["ordinal"] for r in filas if r["status"] != "accepted"]
                ref = captura["reference_ordinal"]
                if ref in aceptadas:
                    aceptadas = [ref] + [i for i in aceptadas if i != ref]
                if rechazadas:
                    seleccion = aceptadas[:2] + rechazadas[:2]
                    seleccion += [i for i in aceptadas + rechazadas if i not in seleccion][
                        : 4 - len(seleccion)
                    ]
                else:
                    seleccion = [inicio, inicio + n // 3, inicio + n // 2, inicio + n - 1]
            else:
                seleccion = [inicio, inicio + n // 3, inicio + n // 2, inicio + n - 1]
            assert len(set(seleccion)) == 4
            indices.extend(seleccion)
        assert captura["reference_ordinal"] in indices
        fuentes = {f["ordinal"]: f for f in captura["frames"]}
        elegidas.append(
            {
                "id": captura["id"],
                "folder": captura["folder"],
                "reference_ordinal": captura["reference_ordinal"],
                "frames": [fuentes[i] for i in sorted(indices)],
                "windows": captura["windows"],
            }
        )
    assert len(elegidas) == 4 and sum(len(c["frames"]) for c in elegidas) == 48
    datos = {
        "schema": 1,
        "corpus_digest": corpus["corpus_digest"],
        "selection_rule": "Cuatro por ventana; aceptados/rechazados si existen, referencia incluida. Sin selección por fase periódica ni por resultado de medición independiente.",
        "captures": elegidas,
    }
    datos["selection_digest"] = huella_datos(datos)
    guardar_json_atomico(SALIDA / "seleccion.json", datos)
    print(json.dumps({c["id"]: [f["ordinal"] for f in c["frames"]] for c in elegidas}))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seleccionar", action="store_true")
    parser.add_argument("--referencias", action="store_true")
    parser.add_argument("--anotar", action="store_true")
    parser.add_argument("--medir", action="store_true")
    args = parser.parse_args()
    if args.seleccionar:
        seleccionar()
    if args.referencias:
        previsualizar_referencias()
    if args.anotar:
        fijar_anotaciones()
    if args.medir:
        medir_independiente()


if __name__ == "__main__":
    main()
