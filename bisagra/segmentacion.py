"""Segmentos de diagnóstico definidos por pérdidas y cambios físicos.

Los límites señalan acontecimientos que requieren revisión; no cambian
la referencia geométrica ni interpolan transformaciones ausentes.
"""

import json
from pathlib import Path

import numpy as np

from .entrada_salida import guardar_json_atomico


def segmentar_registros(filas, ajustes, paso=1):
    """Agrupa medidas en intervalos según pérdida, recuperación y saltos persistentes.

    Recibe filas ordenadas, ajustes y paso del muestreo. Devuelve segmentos
    y eventos con sus índices y resolución temporal. Conserva las medidas
    y la referencia geométrica; un fallo aislado no fuerza otro segmento.
    """
    if not filas:
        return {"segments": [], "events": []}
    eventos = []
    limites = {0: ("tracked", "initial_reference")}
    fallo_inicio = None
    pendiente = False
    ultimo_valido = None
    salto_inicio = None
    salto_cantidad = 0
    umbral = ajustes["segment_failure_run"]
    salto_umbral = ajustes["segment_jump_run"]
    for i, fila in enumerate(filas):
        aceptados = fila["status"] == "accepted"
        geometria = fila.get("reason") == "geometry_changed_requires_new_capture_calibration"
        if not aceptados:
            if fallo_inicio is None:
                fallo_inicio = i
            if not pendiente and (geometria or i - fallo_inicio + 1 >= umbral):
                motivo = "geometry_changed" if geometria else "physical_reference_lost"
                limites[fallo_inicio] = ("review", motivo)
                eventos.append(
                    {
                        "index": fallo_inicio,
                        "detected_at": i,
                        "reason": motivo,
                        "requires_recalibration_review": True,
                    }
                )
                pendiente = True
            salto_inicio = None
            salto_cantidad = 0
            continue
        if pendiente:
            limites[i] = ("tracked", "same_reference_reacquired")
            eventos.append(
                {
                    "index": i,
                    "detected_at": i,
                    "reason": "same_reference_reacquired",
                    "requires_recalibration_review": False,
                }
            )
            ultimo_valido = None
        pendiente = False
        fallo_inicio = None
        matriz = fila.get("matrix")
        if matriz is None:
            continue
        posicion = np.asarray(matriz)[:2, 2]
        dimensiones = fila.get("metadata", {}).get("analysis_shape", [1, 1])
        limite = ajustes["temporal_jump_warning_fraction"] * np.hypot(*dimensiones)
        if ultimo_valido is not None and np.linalg.norm(posicion - ultimo_valido) > limite:
            if salto_inicio is None:
                salto_inicio = i
                salto_cantidad = 1
            else:
                salto_cantidad += 1
            if salto_cantidad >= salto_umbral:
                limites[salto_inicio] = ("tracked", "persistent_registration_change")
                eventos.append(
                    {
                        "index": salto_inicio,
                        "detected_at": i,
                        "reason": "persistent_registration_change",
                        "requires_recalibration_review": True,
                    }
                )
                ultimo_valido = posicion
                salto_inicio = None
                salto_cantidad = 0
        else:
            ultimo_valido = posicion
            salto_inicio = None
            salto_cantidad = 0
    inicios = sorted(limites)
    segmentos = []
    for j, inicio in enumerate(inicios):
        fin = inicios[j + 1] if j + 1 < len(inicios) else len(filas)
        estado, motivo = limites[inicio]
        parte = filas[inicio:fin]
        segmentos.append(
            {
                "id": j,
                "start_index": inicio,
                "end_index_exclusive": fin,
                "start_ordinal": parte[0]["ordinal"],
                "end_ordinal_inclusive": parte[-1]["ordinal"],
                "first_file": parte[0]["source"]["name"],
                "last_file": parte[-1]["source"]["name"],
                "state": estado,
                "trigger": motivo,
                "frames": len(parte),
                "accepted": sum(r["status"] == "accepted" for r in parte),
                "review": sum(r["status"] != "accepted" for r in parte),
                "coordinate_reference": "unchanged_calibration",
            }
        )
    return {
        "schema": 1,
        "sampling_step": paso,
        "boundary_resolution_frames": paso,
        "automatic_recalibration": False,
        "segments": segmentos,
        "events": eventos,
        "note": "Intervals are physical-registration diagnostics; no scene motion is removed and no missing transforms are interpolated.",
    }


def segmentar_analisis(analisis):
    """Lee los bloques, calcula los segmentos y guarda segments.json con su firma."""
    from .perfiles import PREDETERMINADOS
    from .proceso import registros

    analisis = Path(analisis)
    especificacion = json.loads((analisis / "run.json").read_text(encoding="utf-8"))
    ajustes = {**PREDETERMINADOS, **especificacion["calibration"]["profile"]["settings"]}
    resultado = segmentar_registros(
        list(registros(analisis)), ajustes, especificacion["selection"]["step"]
    )
    resultado["run_hash"] = especificacion["run_hash"]
    guardar_json_atomico(analisis / "segments.json", resultado)
    return resultado
