"""Calibración y análisis por bloques desde la línea de órdenes.

Cada análisis conserva su inventario, calibración y firma de código. Solo se
reutilizan bloques cuando la firma coincide; los originales nunca se escriben.
El escritorio añade su propia coordinación recuperable en estabilizacion.py.
"""

import json
import platform
import time
from pathlib import Path

import cv2
import numpy as np

from . import __version__
from .detectores import calibrar_referencia, lados_ancla, localizar
from .entrada_salida import (
    destino_seguro,
    guardar_json_atomico,
    huella_archivo,
    huella_datos,
    inventario,
    leer_analisis,
)
from .geometria import ajustar_geometria, convertir_resultado, diagnostico_contenido
from .perfiles import validar_perfil


def calibrar(fuente, perfil, salida):
    """Calibra las referencias de una imagen y guarda un artefacto verificable.

    Recibe la ruta del fotograma, un perfil y una carpeta de salida nueva
    fuera de los originales. Devuelve el diccionario de calibración y guarda
    calibration.json, templates.npz y una imagen de las anclas. Valida las
    dimensiones físicas solo en los ejes observables antes de crear la salida.
    """
    fuente = Path(fuente).resolve()
    salida = destino_seguro(salida, fuente.parent)
    if salida.exists():
        raise FileExistsError("Usa una carpeta nueva para la calibración")
    perfil = validar_perfil(perfil)
    g, metadatos = leer_analisis(
        fuente, perfil["settings"]["max_width"], perfil.get("preparacion_imagen")
    )
    referencias = []
    plantillas = {}
    for i, ancla in enumerate(perfil["anchors"]):
        informacion, plantilla = calibrar_referencia(g, ancla)
        referencias.append(informacion)
        plantillas[f"a{i}"] = plantilla
        referencias_fisicas = perfil.get("physical", {})
        captura = perfil.get("capture", {})
        if (
            informacion.get("kind", "perforation") == "perforation"
            and referencias_fisicas.get("perforation_mm")
            and captura.get("pixels_per_mm")
        ):
            tamano = np.array(referencias_fisicas["perforation_mm"], dtype=float)
            if captura.get("film_axis", "y") == "x":
                tamano = tamano[::-1]
            escala = np.diag(np.asarray(metadatos["analysis_to_original"]))[:2]
            esperado = tamano * captura["pixels_per_mm"] / escala
            errores = np.abs(np.array(informacion["hole_size"]) / esperado - 1)
            # Una dimensión recortada mide la extensión visible, no el tamaño físico.
            if informacion.get("partial_calibration"):
                ejes_recortados = {
                    0 if lado in ("left", "right") else 1 for lado in lados_ancla(informacion)
                }
                errores = np.delete(errores, sorted(ejes_recortados))
            if errores.size:
                error = float(np.max(errores))
                if error > captura.get("dimension_tolerance_fraction", 0.15):
                    raise ValueError(
                        f"{ancla['id']}: la calibración física no coincide con el tamaño observado"
                    )
                informacion["physical_size_relative_error"] = error
            else:
                informacion["physical_size_validation"] = "both_dimensions_clipped_not_observable"
    # Terminar la validación antes de crear los archivos de calibración.
    salida.mkdir(parents=True)
    np.savez_compressed(salida / "templates.npz", reference=g, **plantillas)
    calibracion = {
        "schema": 1,
        "engine_version": __version__,
        "profile": perfil,
        "reference_file": str(fuente),
        "reference_sha256": huella_archivo(fuente),
        "reference_meta": metadatos,
        "anchors": referencias,
        "templates_sha256": huella_archivo(salida / "templates.npz"),
    }
    guardar_json_atomico(salida / "calibration.json", calibracion)
    dibujo = cv2.cvtColor(np.uint8(g ** (1 / 2.2) * 255), cv2.COLOR_GRAY2BGR)
    for a in referencias:
        x, y, w, h = a["box"]
        cv2.rectangle(dibujo, (x, y), (x + w, y + h), (0, 255, 0), 2)
        cv2.putText(
            dibujo, a["id"], (x, max(20, y - 5)), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 0), 1
        )
    cv2.imwrite(str(salida / "anchors.png"), dibujo)
    return calibracion


def cargar_calibracion(ruta):
    """Carga calibración, perfil validado, imagen de referencia y plantillas.

    Comprueba la huella del archivo NPZ antes de abrirlo sin pickle. Los
    arreglos devueltos son copias independientes del archivo cerrado.
    """
    ruta = Path(ruta)
    datos = json.loads((ruta / "calibration.json").read_text(encoding="utf-8"))
    if huella_archivo(ruta / "templates.npz") != datos["templates_sha256"]:
        raise ValueError("Las plantillas de calibración cambiaron")
    perfil = validar_perfil(datos["profile"])
    archivo = np.load(ruta / "templates.npz", allow_pickle=False)
    referencia = archivo["reference"].copy()
    plantillas = [archivo[f"a{i}"].copy() for i in range(len(datos["anchors"]))]
    archivo.close()
    return datos, perfil, referencia, plantillas


def analizar(raiz, ruta_calibracion, salida, inicio=0, cantidad=None, paso=1, reanudar=False):
    """Procesa una selección de originales y confirma bloques de 32 medidas.

    Los índices comienzan en cero; cantidad=None procesa hasta el final
    y paso controla el muestreo. Devuelve el recuento de cuadros procesados,
    aceptados y pendientes. Guarda especificación, progreso y segmentación.

    Reanudar exige las mismas fuentes, selección, calibración y firma de
    código. Un fallo de lectura o estimación deja ese cuadro para revisión;
    una incompatibilidad del trabajo impide iniciar o continuar el análisis.
    """
    raiz = Path(raiz).resolve()
    salida = destino_seguro(salida, raiz)
    if inicio < 0 or paso < 1 or (cantidad is not None and cantidad < 1):
        raise ValueError("Selección inválida")
    calibracion, perfil, referencia, plantillas = cargar_calibracion(ruta_calibracion)
    ajustes = perfil["settings"]
    todos_archivos = inventario(raiz)
    seleccionados = todos_archivos[inicio::paso]
    if cantidad is not None:
        seleccionados = seleccionados[:cantidad]
    if not seleccionados:
        raise ValueError("La selección está vacía")
    huella_codigo = huella_datos(
        {p.name: huella_archivo(p) for p in Path(__file__).parent.glob("*.py")}
    )
    especificacion = {
        "engine_version": __version__,
        "engine_code_digest": huella_codigo,
        "source_root": str(raiz),
        "source_inventory_digest": huella_datos(todos_archivos),
        "selection": {"start": inicio, "count": cantidad, "step": paso},
        "calibration": calibracion,
        "python": platform.python_version(),
        "opencv": cv2.__version__,
        "numpy": np.__version__,
    }
    analisis_hash = huella_datos(especificacion)
    if salida.exists():
        if not reanudar:
            raise FileExistsError("Usa una carpeta nueva o --reanudar con las mismas entradas")
        anterior = json.loads((salida / "run.json").read_text(encoding="utf-8"))
        if anterior["run_hash"] != analisis_hash:
            raise ValueError(
                "No se puede reanudar: cambiaron la fuente, la calibración, el motor o los parámetros"
            )
    else:
        salida.mkdir(parents=True)
        guardar_json_atomico(salida / "run.json", {"run_hash": analisis_hash, **especificacion})
    total = 0
    aceptados = 0
    revision = 0
    posicion_anterior = None
    tamano_bloque = 32
    iniciado = time.perf_counter()
    for indice_bloque, base in enumerate(range(0, len(seleccionados), tamano_bloque)):
        destino = salida / f"batch_{indice_bloque:06d}.json"
        if destino.exists():
            registros = json.loads(destino.read_text(encoding="utf-8"))
        else:
            registros = []
            for desfase, entrada in enumerate(seleccionados[base : base + tamano_bloque]):
                ruta = raiz / entrada["name"]
                instante = time.perf_counter()
                registro = {
                    "ordinal": inicio + (base + desfase) * paso,
                    "source": entrada,
                    "status": "review",
                    "matrix_source_to_reference_original": None,
                    "warnings": [],
                }
                try:
                    antes = ruta.stat()
                    if antes.st_size != entrada["size"] or antes.st_mtime_ns != entrada["mtime_ns"]:
                        raise ValueError("El original cambió durante el análisis")
                    g, metadatos = leer_analisis(
                        ruta, ajustes["max_width"], perfil.get("preparacion_imagen")
                    )
                    registro["metadata"] = metadatos
                    despues = ruta.stat()
                    if (
                        despues.st_size != entrada["size"]
                        or despues.st_mtime_ns != entrada["mtime_ns"]
                    ):
                        raise ValueError("El original cambió durante la lectura")
                    if (
                        metadatos["original_shape"]
                        != calibracion["reference_meta"]["original_shape"]
                        or g.shape != referencia.shape
                    ):
                        registro["reason"] = "geometry_changed_requires_new_capture_calibration"
                    else:
                        observaciones = [
                            localizar(g, plantilla, ancla, ajustes)
                            for plantilla, ancla in zip(plantillas, calibracion["anchors"])
                        ]
                        resultado = convertir_resultado(
                            ajustar_geometria(observaciones, g.shape, ajustes),
                            observaciones,
                            metadatos,
                            calibracion["reference_meta"],
                        )
                        registro.update(resultado)
                        registro["anchors"] = observaciones
                        registro["content"] = diagnostico_contenido(
                            referencia, g, ajustes["content_roi"]
                        )
                        if resultado["status"] == "accepted":
                            M = np.asarray(resultado["matrix"])
                            if posicion_anterior is not None and np.linalg.norm(
                                M[:2, 2] - posicion_anterior
                            ) > ajustes["temporal_jump_warning_fraction"] * np.hypot(*g.shape):
                                registro["warnings"].append("large_physical_jump_verify_segment")
                            posicion_anterior = M[:2, 2]
                except (ValueError, RuntimeError, OSError, cv2.error) as error:
                    registro.update(
                        status="review",
                        reason="reader_or_estimator_error",
                        error=str(error),
                        matrix=None,
                        matrix_source_to_reference_original=None,
                    )
                registro["seconds"] = time.perf_counter() - instante
                registros.append(registro)
            guardar_json_atomico(destino, registros)
        for registro in registros:
            total += 1
            aceptados += registro["status"] == "accepted"
            revision += registro["status"] != "accepted"
            if registro.get("matrix") is not None:
                posicion_anterior = np.asarray(registro["matrix"])[:2, 2]
        guardar_json_atomico(
            salida / "progress.json",
            {
                "processed": total,
                "selected": len(seleccionados),
                "accepted": aceptados,
                "review": revision,
                "complete": total == len(seleccionados),
                "elapsed_this_invocation_seconds": time.perf_counter() - iniciado,
            },
        )
        print(
            json.dumps(
                {
                    "processed": total,
                    "selected": len(seleccionados),
                    "accepted": aceptados,
                    "review": revision,
                }
            ),
            flush=True,
        )
    from .segmentacion import segmentar_analisis

    segmentar_analisis(salida)
    return {"processed": total, "accepted": aceptados, "review": revision}


def registros(analisis):
    """Itera las medidas de batch_*.json en orden de bloque, sin reescribirlas."""
    for bloque in sorted(Path(analisis).glob("batch_*.json")):
        yield from json.loads(bloque.read_text(encoding="utf-8"))
