"""Generación de imágenes estabilizadas y vistas de diagnóstico.

Las entregas de 16 bits remuestrean el original una sola vez y omiten
estimaciones rechazadas. Las vistas de diagnóstico pueden mostrarlas
sin corregir, con una etiqueta explícita.
"""

import json
from pathlib import Path

import cv2
import numpy as np

from .entrada_salida import (
    destino_seguro,
    guardar_json_atomico,
    leer_analisis,
    leer_color_16,
    validar_orientacion_analisis,
)
from .proceso import registros
from .revision import cargar_correcciones


def representacion(analisis, salida, formato="preview", limite=None, correcciones=None):
    """Genera imágenes en una carpeta nueva y escribe render_manifest.json.

    Admite preview, png16 y tiff16, un límite opcional y correcciones
    manuales. Comprueba tamaño y fecha del original antes de leerlo.
    Las salidas de 16 bits omiten cuadros rechazados; preview los muestra
    sin estabilizar. Devuelve los recuentos generados y omitidos.
    """
    analisis = Path(analisis)
    especificacion = json.loads((analisis / "run.json").read_text(encoding="utf-8"))
    raiz = Path(especificacion["source_root"])
    salida = destino_seguro(salida, raiz)
    if salida.exists():
        raise FileExistsError("La generación de imágenes requiere un destino nuevo")
    if formato not in ["preview", "png16", "tiff16"]:
        raise ValueError("Indica el formato de salida")
    decisiones = cargar_correcciones(correcciones, especificacion)
    salida.mkdir(parents=True)
    bitacora = []
    for i, registro in enumerate(registros(analisis)):
        if limite is not None and i >= limite:
            break
        validar_orientacion_analisis(registro.get("metadata", {}))
        ruta = raiz / registro["source"]["name"]
        atributos = ruta.stat()
        if (
            atributos.st_size != registro["source"]["size"]
            or atributos.st_mtime_ns != registro["source"]["mtime_ns"]
        ):
            raise ValueError(f"El original cambió: {ruta}")
        if ruta.name in decisiones:
            decision = decisiones[ruta.name]
            if decision["source"] != registro["source"]:
                raise ValueError("El original no coincide con la decisión manual")
            registro = {
                **registro,
                "status": "accepted",
                "manual_review": decision,
                "matrix_source_to_reference_original": decision["matrix"],
            }
            R = np.asarray(especificacion["calibration"]["reference_meta"]["analysis_to_original"])
            S = np.asarray(registro["metadata"]["analysis_to_original"])
            registro["matrix"] = (np.linalg.inv(R) @ np.asarray(decision["matrix"]) @ S).tolist()
        entrada = {"source": str(ruta), "status": registro["status"]}
        if "manual_review" in registro:
            entrada["manual_review"] = registro["manual_review"]
        if registro["status"] != "accepted" and formato != "preview":
            entrada["rendered"] = False
            entrada["reason"] = "rejected_estimate"
            bitacora.append(entrada)
            continue
        if formato == "preview":
            imagen, metadatos = leer_analisis(
                ruta,
                especificacion["calibration"]["profile"]["settings"]["max_width"],
                especificacion["calibration"]["profile"].get("preparacion_imagen"),
            )
            if registro["status"] == "accepted":
                M = np.asarray(registro["matrix"])
                imagen = cv2.warpAffine(
                    imagen, M[:2], (imagen.shape[1], imagen.shape[0]), flags=cv2.INTER_LINEAR
                )
            imagen = np.uint8(np.clip(imagen, 0, 1) ** (1 / 2.2) * 255)
            imagen = cv2.cvtColor(imagen, cv2.COLOR_GRAY2BGR)
            cv2.putText(
                imagen,
                "ACEPTADO" if registro["status"] == "accepted" else "REVISAR - SIN CORREGIR",
                (15, 30),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.7,
                (0, 255, 0) if registro["status"] == "accepted" else (0, 0, 255),
                2,
            )
            nombre = f"{i:06d}_{ruta.stem}.jpg"
            descripcion = "8-bit diagnostic; no production color management"
        else:
            imagen, descripcion = leer_color_16(ruta)
            M = np.asarray(registro["matrix_source_to_reference_original"])
            H, W = especificacion["calibration"]["reference_meta"]["original_shape"]
            imagen = cv2.warpAffine(
                imagen, M[:2], (W, H), flags=cv2.INTER_LANCZOS4, borderMode=cv2.BORDER_CONSTANT
            )
            nombre = f"{i:06d}_{ruta.stem}" + (".png" if formato == "png16" else ".tiff")
        if not cv2.imwrite(str(salida / nombre), imagen):
            raise IOError("No se pudo escribir la imagen")
        entrada.update(
            rendered=True,
            file=nombre,
            encoding=descripcion,
            dtype=str(imagen.dtype),
            shape=list(imagen.shape),
        )
        bitacora.append(entrada)
    guardar_json_atomico(
        salida / "render_manifest.json",
        {
            "format": formato,
            "source_run": str(analisis.resolve()),
            "geometric_resampling": "once; black uncovered borders; no crop",
            "registros": bitacora,
        },
    )
    return {
        "rendered": sum(r["rendered"] for r in bitacora),
        "skipped": sum(not r["rendered"] for r in bitacora),
    }
