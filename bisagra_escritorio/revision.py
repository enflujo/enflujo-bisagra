"""Decisiones auditables de entrega, separadas de las medidas originales.

El historial se asocia a run_hash y a la identidad de cada archivo fuente.
Aplicar decisiones produce filas efectivas; nunca reescribe los bloques
estimados ni convierte una exclusión en una estimación aceptada.
"""

import copy
import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from bisagra.entrada_salida import guardar_json_atomico

ACCIONES = {
    "approve": "Aprobado",
    "manual": "Corrección manual",
    "keep": "Conservar sin estabilizar",
    "exclude": "Excluir de la entrega",
    "pending": "Sin decisión manual",
}


def ruta_analisis(trabajo):
    """Acepta la carpeta del trabajo o del análisis y devuelve la ruta del análisis."""
    p = Path(trabajo)
    return p if (p / "run.json").exists() else p / "analysis"


def cargar_decisiones(trabajo, especificacion, filas):
    """Valida el historial y devuelve la última decisión vigente de cada cuadro.

    Comprueba run_hash, identidad de originales, acción y motivo. Una
    decisión pending retira la decisión anterior sin borrar su historial.
    """
    p = ruta_analisis(trabajo) / "review_decisions.json"
    if not p.exists():
        return {}
    datos = json.loads(p.read_text(encoding="utf-8"))
    if datos["run_hash"] != especificacion["run_hash"]:
        raise ValueError("Las decisiones pertenecen a otro análisis.")
    fuentes = {r["source"]["name"]: r["source"] for r in filas}
    decisions = {}
    for d in datos["history"]:
        if fuentes.get(d["frame"]) != d["source"]:
            raise ValueError("El inventario de una decisión no coincide: " + d["frame"])
        if d["action"] not in ACCIONES or not d.get("reason", "").strip():
            raise ValueError("Decisión de revisión inválida.")
        if d["action"] == "pending":
            decisions.pop(d["frame"], None)
        else:
            decisions[d["frame"]] = d
    return decisions


def validar_rigida(matriz):
    """Valida una matriz 3×3 finita, sin escala, reflexión ni perspectiva."""
    m = np.asarray(matriz, dtype=float)
    if (
        m.shape != (3, 3)
        or not np.isfinite(m).all()
        or not np.allclose(m[2], [0, 0, 1])
        or not np.allclose(m[:2, :2].T @ m[:2, :2], np.eye(2), atol=1e-6)
        or np.linalg.det(m[:2, :2]) < 0
    ):
        raise ValueError(
            "La corrección manual debe ser rígida y finita, sin escala ni perspectiva."
        )
    return m.tolist()


def guardar_decision(trabajo, fila, accion, motivo, matriz=None):
    """Guarda una decisión de revisión para una fila y devuelve su entrada de historial."""
    return guardar_decisiones(trabajo, [fila], accion, motivo, matriz)[0]


def guardar_decisiones(trabajo, filas, accion, motivo, matriz=None):
    """Valida todo el conjunto antes de añadir decisiones con una escritura atómica.

    Contrasta cada fila con los bloques guardados. Aprobar requiere una
    medida aceptada y la corrección manual se limita a un cuadro. Conserva
    acción, motivo, matriz, identidad del original y fecha UTC.
    """
    if not filas:
        raise ValueError("Selecciona al menos un fotograma.")
    if accion not in ACCIONES or not motivo.strip():
        raise ValueError("Selecciona una acción y escribe el motivo de la revisión.")
    if accion == "manual" and len(filas) != 1:
        raise ValueError("El ajuste manual corresponde a un solo fotograma.")
    analisis = ruta_analisis(trabajo)
    especificacion = json.loads((analisis / "run.json").read_text(encoding="utf-8"))
    entradas = []
    bloques = {}
    for fila in filas:
        indice = (fila["ordinal"] - especificacion["selection"]["start"]) // especificacion[
            "selection"
        ].get("step", 1)
        bloque = analisis / f"batch_{indice // 32:06d}.json"
        if bloque not in bloques:
            bloques[bloque] = (
                json.loads(bloque.read_text(encoding="utf-8")) if bloque.exists() else []
            )
        guardado = next(
            (r for r in bloques[bloque] if r["source"]["name"] == fila["source"]["name"]), None
        )
        if (
            guardado is None
            or guardado["source"] != fila["source"]
            or guardado["ordinal"] != fila["ordinal"]
        ):
            raise ValueError("El cuadro no coincide con las medidas guardadas.")
        correccion = matriz
        if accion == "approve":
            if (
                guardado.get("status") != "accepted"
                or guardado.get("matrix_source_to_reference_original") is None
            ):
                raise ValueError(
                    "No hay una corrección válida para aprobar en todos los cuadros seleccionados. Ajusta esos cuadros individualmente."
                )
            correccion = guardado["matrix_source_to_reference_original"]
        correccion = validar_rigida(correccion) if accion in ("manual", "approve") else None
        entradas.append(
            {
                "frame": guardado["source"]["name"],
                "source": guardado["source"],
                "ordinal": guardado["ordinal"],
                "action": accion,
                "reason": motivo.strip(),
                "matrix": correccion,
                "utc": datetime.now(timezone.utc).isoformat(),
            }
        )
    ruta = analisis / "review_decisions.json"
    datos = {"schema": 1, "run_hash": especificacion["run_hash"], "history": []}
    if ruta.exists():
        datos = json.loads(ruta.read_text(encoding="utf-8"))
        if datos["run_hash"] != especificacion["run_hash"]:
            raise ValueError("Las decisiones pertenecen a otro análisis.")
    datos["history"].extend(entradas)
    guardar_json_atomico(ruta, datos)
    return entradas


def aplicar_decisiones(trabajo, especificacion, filas):
    """Produce filas efectivas sin modificar los bloques estimados.

    Las aprobaciones y correcciones manuales aportan la matriz de entrega.
    Conservar o excluir deja el cuadro sin corrección. Si no hay decisiones,
    devuelve la lista recibida; las filas con cambios se copian en profundidad.
    """
    decisions = cargar_decisiones(trabajo, especificacion, filas)
    resultado = []
    if not decisions:
        return filas
    for fila in filas:
        d = decisions.get(fila["source"]["name"])
        if not d:
            resultado.append(fila)
            continue
        efectiva = copy.deepcopy(fila)
        efectiva["review_decision"] = d
        efectiva["estimated_status"] = fila["status"]
        if d["action"] in ("approve", "manual"):
            efectiva["status"] = "accepted"
            efectiva["matrix_source_to_reference_original"] = validar_rigida(d["matrix"])
            R = np.asarray(especificacion["calibration"]["reference_meta"]["analysis_to_original"])
            S = np.asarray(fila["metadata"]["analysis_to_original"])
            efectiva["matrix"] = (np.linalg.inv(R) @ np.asarray(d["matrix"]) @ S).tolist()
        elif d["action"] in ("keep", "exclude"):
            efectiva["status"] = "review"
            efectiva["matrix"] = None
            efectiva["matrix_source_to_reference_original"] = None
        resultado.append(efectiva)
    return resultado


def estado_revision(fila):
    """Obtiene la decisión explícita o el estado automático de una fila."""
    accion = fila.get("review_decision", {}).get("action")
    if accion:
        return accion
    if fila.get("status") != "accepted":
        return "review"
    if fila.get("warnings"):
        return "warning"
    return "accepted"


def necesita_revision(fila):
    """Indica si falta resolver una medida rechazada o un aviso."""
    return estado_revision(fila) in ("review", "warning")


def distintivo(fila):
    """Devuelve el texto y color de estado compartidos por los visores de revisión."""
    return {
        "review": ("PENDIENTE · SIN CORRECCIÓN VÁLIDA", "#ef6d6d"),
        "warning": ("AVISO · CORRECCIÓN DISPONIBLE", "#efbf58"),
        "approve": ("VALIDADO · ESTIMACIÓN APROBADA", "#73b7f0"),
        "manual": ("VALIDADO · CORRECCIÓN MANUAL", "#73b7f0"),
        "keep": ("RESUELTO · CONSERVAR SIN ESTABILIZAR", "#da9855"),
        "exclude": ("RESUELTO · EXCLUIDO DEL VÍDEO", "#a787cc"),
        "accepted": ("ACEPTADO AUTOMÁTICAMENTE · SIN AVISOS", "#62cba4"),
    }[estado_revision(fila)]


def etiqueta_estado(fila):
    """Devuelve una descripción legible del estado efectivo de una fila."""
    return {
        **ACCIONES,
        "accepted": "Estabilización aceptada",
        "review": "Sin corrección válida",
        "warning": "Aviso por revisar",
    }[estado_revision(fila)]


def filas_entrega(filas):
    """Filtra las exclusiones explícitas conservando el orden de las demás filas."""
    return [r for r in filas if r.get("review_decision", {}).get("action") != "exclude"]
