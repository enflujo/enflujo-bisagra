"""Anotaciones visuales del inventario del 2 de diciembre; no verdad geométrica.

Los identificadores se contrastan con carpeta y patrón en el archivo resultante.
No ejecuta seguimiento ni altera los originales o las medidas de la aplicación.
"""

import csv
import json
from collections import Counter
from pathlib import Path

from bisagra.entrada_salida import guardar_json_atomico


def main():
    destino = Path("results/inventario_materiales_20261202")
    datos = json.loads((destino / "inventario.json").read_text(encoding="utf-8"))
    notas = {}

    def anotar(ids, categoria, ubicacion, comentario):
        for n in ids:
            notas[f"C{n:03d}"] = dict(
                perforaciones=categoria, ubicacion=ubicacion, observacion=comentario
            )

    anotar(
        [1, 3, 4, 7, 10, 12, 15, 17, 18, 19, 20, 29, 30, 31],
        "varias_completas",
        "izquierda",
        "Al menos dos contornos completos en la lámina. No implica giro medible con precisión suficiente.",
    )
    anotar(
        [6, 8, 9, 11, 13, 14, 16, 25, 27, 28, 95],
        "varias_completas",
        "derecha",
        "Al menos dos contornos completos en la lámina.",
    )
    anotar(
        [5, 26],
        "varias_completas",
        "ambos_laterales",
        "Cuatro perforaciones completas; buena separación espacial.",
    )
    anotar(
        [2],
        "varias_parciales",
        "derecha",
        "Dos perforaciones cortadas por el lateral del sensor; sus extremos redondeados visibles permiten estudiar referencias parciales.",
    )
    anotar(
        [21, 22],
        "una_completa",
        "izquierda",
        "Una perforación completa principal. No equiparar cantidad de píxeles con evidencia angular independiente.",
    )
    anotar(
        [23],
        "parciales_en_esquinas_sensor",
        "superior_derecha_e_inferior_derecha",
        "Fragmentos pequeños cortados por lateral y borde superior/inferior. Escena muy oscura en 99–101 ordinales; calibración física aún potencialmente útil.",
    )
    anotar(
        [24],
        "multiples_parciales",
        "ambos_laterales_y_esquinas",
        "Porciones estrechas a ambos lados; también hay recortes superior/inferior. Escena oscura.",
    )
    anotar(
        [32, 33, 34, 35, 36],
        "completas_y_recortes_extremos",
        "izquierda",
        "Al menos dos referencias completas; pueden existir perforaciones adicionales cortadas arriba o abajo.",
    )
    anotar(
        [37],
        "completa_y_parcial",
        "izquierda_y_superior",
        "Una referencia completa y otra cortada por el borde superior; entorno claro.",
    )
    anotar(
        [38],
        "parciales_extremas_ambiguas",
        "esquinas_izquierdas",
        "Alrededor de 100 casi no se ve perforación; 99 y 101 muestran pequeños fragmentos cambiantes. Daño de emulsión muy marcado. Revisados los tres cuadros; no declarar ausencia absoluta de soporte ni capacidad de pose completa.",
    )
    anotar(
        [39],
        "parciales_en_esquinas_sensor",
        "superior_izquierda_e_inferior_izquierda",
        "Fragmentos estrechos cortados por lateral y borde superior/inferior; revisados 99–101.",
    )
    anotar(
        [40],
        "varias_completas",
        "izquierda",
        "Dos perforaciones sobre material claro; menor contraste alrededor de los huecos.",
    )
    anotar(
        range(61, 77),
        "centrales_completa_y_parcial",
        "centro_superior_e_inferior",
        "Referencia central completa y otra tocando o cruzando el límite superior/inferior; no asumir ambas completas.",
    )
    anotar(
        [77, 78],
        "varias_completas",
        "izquierda",
        "Dos perforaciones pequeñas completas; campo de imagen con varios cuadros de película visibles.",
    )
    anotar(
        list(range(79, 85)) + list(range(87, 95)),
        "una_completa",
        "izquierda",
        "Una perforación principal completa, con contraste de escena variable; no inferir giro fiable solo de su forma.",
    )
    anotar(
        [85, 86],
        "una_parcial",
        "izquierda",
        "Una perforación cortada por el lateral del sensor. Revisados 99–101; falta un lado completo.",
    )
    anotar(
        range(41, 61),
        "no_es_pelicula_digitalizada",
        "no_aplica",
        "Fotografías de latas, etiquetas y derivados de fotogrametría. Se conservan en inventario y se excluyen del corpus de estabilización.",
    )

    motivos = {
        "C001": "Control con perforaciones completas y DNG de 16 bits almacenados.",
        "C002": "Dos referencias parciales a la derecha; comparación con material ya trabajado.",
        "C005": "Cuatro referencias separadas, rayas y estructura de imagen compleja.",
        "C023": "Muy poco contorno en dos esquinas del sensor; escena oscura.",
        "C024": "Referencias parciales estrechas a ambos lados.",
        "C026": "Reserva: cuatro referencias sobre entorno claro, menor contraste.",
        "C038": "Daño fuerte y soporte casi ausente/intermitente en la muestra.",
        "C039": "Reserva: fragmentos estrechos en esquinas, captura distinta de C023.",
        "C061": "Perforaciones centrales y daño de emulsión.",
        "C077": "Dos perforaciones pequeñas y encuadre con varios cuadros visibles.",
        "C085": "Reserva: una única perforación parcial lateral.",
        "C095": "16 mm, dos perforaciones completas, otra captura larga.",
    }
    reserva = {"C026", "C039", "C085"}
    revisiones = []
    for s in datos["sequences"]:
        nota = notas[s["id"]]
        dng = s["pattern"][2] == ".dng"
        if dng and s["count"] < 102:
            uso = "diagnostico_corto_auxiliar"
        elif dng:
            uso = "captura_pelicula"
        else:
            uso = "auxiliar_excluido"
        fila = dict(
            id=s["id"],
            folder=s["folder"],
            pattern=s["pattern"],
            frames=s["count"],
            uso=uso,
            **nota,
            revision="inspeccion_visual_de_lamina; trios_ampliados_en_casos_limite",
            referencia_temporal=s["sample_selection"],
            contact_sheet=s["contact_sheet"],
            corpus="reserva_provisional"
            if s["id"] in reserva
            else ("desarrollo_propuesto" if s["id"] in motivos else "no_seleccionado"),
            motivo_seleccion=motivos.get(s["id"], ""),
        )
        if s["id"] in motivos:
            n = s["count"]
            fila["ventanas_propuestas_ordinal_base_cero"] = [
                {"start": 84, "count": 32},
                {"start": n // 2 - 16, "count": 32},
                {"start": n - 116, "count": 32},
            ]
        revisiones.append(fila)
    resumen = {
        "fecha": "2026-12-02",
        "dng_files": sum(s["count"] for s in datos["sequences"] if s["pattern"][2] == ".dng"),
        "dng_sequences": sum(s["pattern"][2] == ".dng" for s in datos["sequences"]),
        "all_numeric_image_groups": len(revisiones),
        "decoded_samples": sum(len(s["samples"]) for s in datos["sequences"]),
        "dng_samples": sum(
            len(s["samples"]) for s in datos["sequences"] if s["pattern"][2] == ".dng"
        ),
        "by_usage": dict(Counter(r["uso"] for r in revisiones)),
        "by_perforation": dict(
            Counter(r["perforaciones"] for r in revisiones if r["uso"] != "auxiliar_excluido")
        ),
        "sample_geometry": dict(
            Counter(
                str(m["metadata"]["original_shape"])
                for s in datos["sequences"]
                if s["pattern"][2] == ".dng"
                for m in s["samples"]
            )
        ),
        "source_access_errors": datos["scope"]["errors"],
        "sample_errors": [
            m for s in datos["sequences"] for m in s["samples"] if m.get("state") != "decoded"
        ],
        "proposed_corpus": {
            "captures": 12,
            "development": 9,
            "reserve": 3,
            "windows_per_capture": 3,
            "frames_per_window": 32,
            "frames_total": 1152,
            "executed": False,
        },
        "limitations": [
            "Las láminas solo identifican geometría aparente; no son medidas de error o verdad terreno.",
            "La distribución completa de una bobina puede cambiar después de 99–101.",
            "Todas las muestras DNG tienen 4056 × 3040 píxeles; los tags son de la familia Raspberry Pi/PiDNG/HQ Camera. No representa diversidad demostrada de cámaras, resoluciones o digitalizadoras.",
            "Carpeta no equivale necesariamente a bobina independiente. Confirmar parentesco de materiales antes de congelar reserva.",
            "La reserva es una propuesta sin evaluación del motor, no un benchmark ciego certificado.",
            "Los 102 CR3, los vídeos, audios y sidecars se cuentan en exploracion.json; no se decodifican como secuencias de película.",
            "C093 salta de 03616 a 03620: tres números ausentes, sin inferir pérdida durante captura.",
            "No se midieron tamaños totales ni checksums de los 347567 DNG; se verificó tamaño/fecha antes y después de leer las muestras.",
        ],
    }
    guardar_json_atomico(
        destino / "revision_visual.json", {"summary": resumen, "captures": revisiones}
    )
    columnas = [
        "id",
        "folder",
        "frames",
        "uso",
        "perforaciones",
        "ubicacion",
        "observacion",
        "corpus",
        "motivo_seleccion",
        "contact_sheet",
    ]
    with (destino / "inventario_revisado.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=columnas, extrasaction="ignore")
        w.writeheader()
        w.writerows(revisiones)
    lineas = [
        "INVENTARIO LOCAL DE MATERIAL — 2 DE DICIEMBRE DE 2026",
        "",
        "Originales consultados solo para lectura. Motor sin modificaciones.",
        json.dumps(resumen, ensure_ascii=False, indent=2),
        "",
        "PROPUESTA ACOTADA: 12 CAPTURAS / 1152 FOTOGRAMAS (SIN EJECUTAR)",
        "",
    ]
    for r in revisiones:
        if r["id"] in motivos:
            lineas += [
                f"{r['id']} | {r['corpus']} | {r['folder']}",
                r["motivo_seleccion"],
                "Ventanas (índice base cero): "
                + json.dumps(r["ventanas_propuestas_ordinal_base_cero"]),
                "",
            ]
    lineas += [
        "No se reajustaron umbrales ni se ejecutó estabilización. Próxima tarea: verificar las ventanas y fijar el corpus antes de medir la línea de base."
    ]
    (destino / "Informe.txt").write_text("\n".join(lineas), encoding="utf-8")
    print(json.dumps(resumen, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
