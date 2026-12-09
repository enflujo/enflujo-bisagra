"""Inventario local de solo lectura y muestras alrededor del cuadro 100.

Las láminas son diagnósticos de intensidad, no pruebas de color ni de precisión.
Ejecutar desde la raíz: python -m herramientas.investigacion.inventariar_materiales
"""

import argparse
import csv
import json
import os
import re
from collections import defaultdict
from pathlib import Path

import cv2
import numpy as np
import tifffile
from PIL import Image, ImageDraw, ImageFont

from bisagra.entrada_salida import clave_natural, guardar_json_atomico, leer_analisis

EXTENSIONES = {
    ".dng",
    ".tif",
    ".tiff",
    ".png",
    ".jpg",
    ".jpeg",
    ".dpx",
    ".exr",
    ".cr2",
    ".nef",
    ".arw",
}
LECTORES = {".dng", ".tif", ".tiff", ".png", ".jpg", ".jpeg"}


def familia(path):
    coincidencia = re.search(r"(\d+)(\D*)$", path.stem)
    if coincidencia is None:
        return None
    return (path.stem[: coincidencia.start()], coincidencia[2], path.suffix.lower())


def numero(path):
    coincidencia = re.search(r"(\d+)(\D*)$", path.stem)
    return int(coincidencia[1]) if coincidencia else None


def fuente(tamano=17):
    try:
        return ImageFont.truetype("C:/Windows/Fonts/arial.ttf", tamano)
    except OSError:
        return ImageFont.load_default()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--destino", type=Path, default=Path("results/inventario_materiales_20261202")
    )
    parser.add_argument(
        "--rutas",
        nargs="+",
        type=Path,
        help="Rehacer el recorrido de estas raíces, sin seguir enlaces.",
    )
    args = parser.parse_args()
    destino = args.destino.resolve()
    if args.rutas:
        for raiz in args.rutas:
            if destino == raiz.resolve() or destino.is_relative_to(raiz.resolve()):
                raise ValueError("El inventario debe guardarse fuera de los originales.")
        destino.mkdir(parents=True, exist_ok=True)
        raices = []
        errores = []
        for raiz in args.rutas:
            extensiones = defaultdict(int)
            grupos = []
            pendientes = [raiz]
            while pendientes:
                carpeta = pendientes.pop()
                imagenes = defaultdict(int)
                try:
                    with os.scandir(carpeta) as entradas:
                        for entrada in entradas:
                            if entrada.is_symlink() or (
                                hasattr(entrada, "is_junction") and entrada.is_junction()
                            ):
                                continue
                            if entrada.is_dir(follow_symlinks=False):
                                pendientes.append(Path(entrada.path))
                            elif entrada.is_file(follow_symlinks=False):
                                extension = Path(entrada.name).suffix.lower()
                                extensiones[extension] += 1
                                if extension in EXTENSIONES:
                                    imagenes[extension] += 1
                    if imagenes:
                        grupos.append({"folder": str(carpeta), "images": dict(imagenes)})
                except OSError as error:
                    errores.append({"path": str(carpeta), "error": str(error)})
            raices.append(
                {"root": str(raiz), "extensions": dict(extensiones), "image_folders": grupos}
            )
            print(f"Recorrido: {raiz}", flush=True)
        guardar_json_atomico(destino / "exploracion.json", {"roots": raices, "errors": errores})
    exploracion = json.loads((destino / "exploracion.json").read_text(encoding="utf-8"))
    for raiz in exploracion["roots"]:
        original = Path(raiz["root"]).resolve()
        if destino == original or destino.is_relative_to(original):
            raise ValueError("El inventario debe guardarse fuera de los originales.")
    secuencias = []
    omitidas = []
    for raiz in exploracion["roots"]:
        for grupo in sorted(raiz["image_folders"], key=lambda g: g["folder"].lower()):
            carpeta = Path(grupo["folder"])
            familias = defaultdict(list)
            try:
                with os.scandir(carpeta) as entradas:
                    for entrada in entradas:
                        path = Path(entrada.path)
                        if path.suffix.lower() not in EXTENSIONES or not entrada.is_file(
                            follow_symlinks=False
                        ):
                            continue
                        clave = familia(path)
                        if clave is not None:
                            familias[clave].append(path)
            except OSError as error:
                omitidas.append({"folder": str(carpeta), "reason": str(error)})
                continue
            for clave, archivos in sorted(familias.items()):
                if len(archivos) < 3:
                    omitidas.append(
                        {
                            "folder": str(carpeta),
                            "pattern": list(clave),
                            "files": len(archivos),
                            "reason": "menos_de_tres_archivos_numerados",
                        }
                    )
                    continue
                archivos.sort(key=clave_natural)
                indice_por_numero = {numero(p): i for i, p in enumerate(archivos)}
                indices = [indice_por_numero[n] for n in (99, 100, 101) if n in indice_por_numero]
                criterio = "numero_en_nombre_99_100_101"
                if not indices:
                    indices = [i for i in (98, 99, 100) if i < len(archivos)]
                    criterio = "posicion_ordinal_99_100_101_base_uno"
                if not indices:
                    indices = [len(archivos) // 2]
                    criterio = "secuencia_corta_cuadro_central"
                numeros = sorted(set(numero(p) for p in archivos))
                discontinuidades = [
                    {"after": a, "before": b, "missing": b - a - 1}
                    for a, b in zip(numeros, numeros[1:])
                    if b - a > 1
                ]
                secuencias.append(
                    {
                        "id": f"C{len(secuencias) + 1:03d}",
                        "root": raiz["root"],
                        "folder": str(carpeta),
                        "pattern": list(clave),
                        "count": len(archivos),
                        "first_file": archivos[0].name,
                        "last_file": archivos[-1].name,
                        "numbering_gaps": discontinuidades,
                        "sample_selection": criterio,
                        "samples": [
                            {
                                "path": str(archivos[i]),
                                "ordinal_zero_based": i,
                                "filename_number": numero(archivos[i]),
                            }
                            for i in indices
                        ],
                        "visual_review": "pendiente",
                        "candidate_corpus": False,
                    }
                )
    guardar_json_atomico(
        destino / "inventario.json",
        {
            "scope": exploracion,
            "sequences": secuencias,
            "omitted": omitidas,
            "limitations": [
                "Agrupación por carpeta, extensión y último bloque numérico del nombre; no identidad de bobina.",
                "Las muestras no certifican todo el tramo ni la estabilización.",
                "No se calcularon checksums de todos los originales.",
                "Láminas de intensidad con ajuste de percentiles solo para inspección; no prueba de color.",
            ],
        },
    )
    muestras_dir = destino / "muestras"
    muestras_dir.mkdir(exist_ok=True)
    texto = fuente()
    for secuencia in secuencias:
        if secuencia["pattern"][2] == ".dng":
            try:
                muestra = secuencia["samples"][len(secuencia["samples"]) // 2]
                with tifffile.TiffFile(muestra["path"]) as tiff:
                    tags = tiff.pages[0].tags
                    secuencia["capture_tags"] = {
                        nombre: tags[nombre].value
                        for nombre in ("Make", "Model", "UniqueCameraModel", "Software")
                        if nombre in tags
                    }
            except (OSError, ValueError) as error:
                secuencia["capture_tags_error"] = str(error)
        panel = Image.new("RGB", (2160, 620), "#202020")
        lapiz = ImageDraw.Draw(panel)
        for j, muestra in enumerate(secuencia["samples"]):
            path = Path(muestra["path"])
            try:
                antes = path.stat()
                muestra.update(size=antes.st_size, mtime_ns=antes.st_mtime_ns)
                if path.suffix.lower() not in LECTORES:
                    raise ValueError("Formato sin lector en el motor actual")
                gris, meta = leer_analisis(path, ancho_maximo=1600)
                despues = path.stat()
                if (antes.st_size, antes.st_mtime_ns) != (despues.st_size, despues.st_mtime_ns):
                    raise ValueError("El original cambió durante la lectura")
                muestra["metadata"] = meta
                bajos, altos = np.percentile(gris, [0.5, 99.8])
                muestra["display_percentiles"] = [float(bajos), float(altos)]
                vista = np.uint8(
                    np.clip((gris - bajos) / max(float(altos - bajos), 0.001), 0, 1) ** 0.5 * 255
                )
                imagen = Image.fromarray(vista).convert("RGB")
                imagen.thumbnail((710, 548))
                panel.paste(
                    imagen, (720 * j + (720 - imagen.width) // 2, 70 + (548 - imagen.height) // 2)
                )
                imagen.save(muestras_dir / f"{secuencia['id']}_{j}.jpg", quality=94)
                muestra["preview"] = f"muestras/{secuencia['id']}_{j}.jpg"
                lapiz.text((720 * j + 8, 30), path.name, fill="white", font=texto)
                lapiz.text(
                    (720 * j + 8, 50),
                    f"Ordinal {muestra['ordinal_zero_based']} | {meta['original_shape']}",
                    fill="white",
                    font=texto,
                )
                muestra["state"] = "decoded"
            except (ValueError, RuntimeError, OSError, cv2.error) as error:
                muestra.update(state="error", error=str(error))
                lapiz.text((720 * j + 8, 85), str(error)[:80], fill="#ff9090", font=texto)
        lapiz.text((8, 5), f"{secuencia['id']} | {secuencia['folder']}", fill="white", font=texto)
        panel.save(muestras_dir / f"{secuencia['id']}_trio.jpg", quality=92)
        secuencia["contact_sheet"] = f"muestras/{secuencia['id']}_trio.jpg"
        guardar_json_atomico(
            destino / "inventario.json",
            {
                "scope": exploracion,
                "sequences": secuencias,
                "omitted": omitidas,
                "limitations": [
                    "Muestras locales, no certificación de la bobina.",
                    "Vistas de intensidad con percentiles; no prueba de color.",
                    "Número en nombre y ordinal se registran por separado.",
                    "Identidad por tamaño/fecha; no checksum de todos los originales.",
                ],
            },
        )
        print(f"{secuencia['id']}: {secuencia['count']} | {secuencia['folder']}", flush=True)
    for pagina, inicio in enumerate(range(0, len(secuencias), 12), 1):
        hoja = Image.new("RGB", (1500, 1440), "#202020")
        lapiz = ImageDraw.Draw(hoja)
        for j, s in enumerate(secuencias[inicio : inicio + 12]):
            x, y = (j % 3) * 500, (j // 3) * 360
            seleccion = next(
                (m for m in s["samples"] if m.get("filename_number") == 100 and m.get("preview")),
                None,
            )
            seleccion = seleccion or next((m for m in s["samples"] if m.get("preview")), None)
            lapiz.text(
                (x + 8, y + 4),
                f"{s['id']} | {s['count']} | {Path(s['folder']).name[:38]}",
                fill="white",
                font=texto,
            )
            if seleccion:
                with Image.open(destino / seleccion["preview"]) as im:
                    im.thumbnail((490, 320))
                    hoja.paste(im, (x + (500 - im.width) // 2, y + 32 + (320 - im.height) // 2))
        hoja.save(destino / f"lamina_{pagina:02d}.jpg", quality=94)
    with (destino / "inventario.csv").open("w", encoding="utf-8-sig", newline="") as archivo:
        columnas = [
            "id",
            "root",
            "folder",
            "pattern",
            "count",
            "first_file",
            "last_file",
            "sample_selection",
            "contact_sheet",
        ]
        escritor = csv.DictWriter(archivo, fieldnames=columnas, extrasaction="ignore")
        escritor.writeheader()
        escritor.writerows(secuencias)
    print(
        json.dumps(
            {
                "sequences": len(secuencias),
                "frames": sum(s["count"] for s in secuencias),
                "samples": sum(len(s["samples"]) for s in secuencias),
                "output": str(destino),
            },
            ensure_ascii=False,
        ),
        flush=True,
    )


if __name__ == "__main__":
    main()
