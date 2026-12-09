"""Correcciones manuales de la línea de órdenes, separadas de las medidas.

Las decisiones guardan su motivo, fecha e identidad del original. El
escritorio mantiene su historial de revisión en bisagra_escritorio.revision.
"""

import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from .entrada_salida import destino_seguro, guardar_json_atomico
from .proceso import registros


def guardar_correccion(analisis, salida, frame, matriz, reason):
    """Añade una corrección rígida manual con motivo e identidad del original.

    La matriz transforma fuente→referencia en píxeles originales. Guarda
    un historial separado, ligado a run_hash, y devuelve su recuento.
    Rechaza matrices no rígidas, cuadros ajenos o un motivo vacío.
    """
    analisis = Path(analisis)
    especificacion = json.loads((analisis / "run.json").read_text(encoding="utf-8"))
    salida = destino_seguro(salida, especificacion["source_root"])
    if not reason.strip():
        raise ValueError("Indica un motivo para la revisión")
    M = np.asarray(matriz, dtype=float)
    if M.shape != (3, 3) or not np.all(np.isfinite(M)) or not np.allclose(M[2], [0, 0, 1]):
        raise ValueError("Matriz afín inválida")
    if (
        not np.allclose(M[:2, :2].T @ M[:2, :2], np.eye(2), atol=1e-6)
        or np.linalg.det(M[:2, :2]) < 0
    ):
        raise ValueError(
            "Las decisiones manuales de la versión 0.2 solo admiten traslación y rotación"
        )
    registro = next((r for r in registros(analisis) if r["source"]["name"] == frame), None)
    if registro is None:
        raise ValueError("El fotograma no pertenece a este análisis")
    datos = {"schema": 1, "run_hash": especificacion["run_hash"], "decisions": []}
    if salida.exists():
        datos = json.loads(salida.read_text(encoding="utf-8"))
        if datos["run_hash"] != especificacion["run_hash"]:
            raise ValueError("Las correcciones pertenecen a otro análisis")
    datos["decisions"].append(
        {
            "frame": frame,
            "source": registro["source"],
            "matrix": M.tolist(),
            "reason": reason,
            "utc": datetime.now(timezone.utc).isoformat(),
        }
    )
    guardar_json_atomico(salida, datos)
    return {"frame": frame, "decision_count": len(datos["decisions"])}


def cargar_correcciones(ruta, especificacion):
    """Carga la última corrección de cada cuadro y verifica el análisis asociado.

    Devuelve un diccionario por nombre de fotograma; None produce uno
    vacío. Valida matrices rígidas finitas y motivos antes de aplicarlas.
    """
    if ruta is None:
        return {}
    datos = json.loads(Path(ruta).read_text(encoding="utf-8"))
    if datos["run_hash"] != especificacion["run_hash"]:
        raise ValueError("El análisis de las correcciones no coincide")
    decisiones = {}
    for d in datos["decisions"]:
        M = np.asarray(d["matrix"], dtype=float)
        if (
            M.shape != (3, 3)
            or not np.all(np.isfinite(M))
            or not np.allclose(M[2], [0, 0, 1])
            or not np.allclose(M[:2, :2].T @ M[:2, :2], np.eye(2), atol=1e-6)
            or np.linalg.det(M[:2, :2]) < 0
        ):
            raise ValueError("Transformación revisada inválida")
        if not d["reason"].strip():
            raise ValueError("Falta el motivo de revisión")
        decisiones[d["frame"]] = d
    return decisiones
