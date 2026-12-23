"""Análisis recuperables, observación sin escritura y entregas parciales congeladas."""

import copy
import inspect
import json
import os
import shutil
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path

import cv2
import numpy as np

from bisagra.concurrencia import mapear_acotado
from bisagra.entrada_salida import (
    destino_seguro,
    huella_archivo,
    huella_datos,
    inventario_fuente,
)
from bisagra.entrada_salida import guardar_json_atomico as _guardar_json_atomico
from bisagra.proceso import calibrar, cargar_calibracion
from bisagra.segmentacion import segmentar_registros
from bisagra_escritorio.herramientas_video import ejecutable

from .revision import aplicar_decisiones, ruta_analisis


def guardar_json_atomico(ruta, datos):
    """Guarda JSON y reintenta bloqueos breves de reemplazo en Windows.

    Delega en la escritura atómica del motor. Solo reintenta PermissionError
    con esperas acotadas; cualquier otro error se propaga inmediatamente.
    """
    for retraso in (0, 0.01, 0.03, 0.1, 0.2):
        if retraso:
            time.sleep(retraso)
        try:
            return _guardar_json_atomico(ruta, datos)
        except PermissionError:
            if retraso == 0.2:
                raise


class Control(threading.Event):
    """Señal compartida de cancelación con una solicitud de pausa independiente.

    La cancelación usa la interfaz de threading.Event. La pausa se comprueba
    en puntos seguros para conservar los bloques ya confirmados.
    """

    def __init__(self):
        super().__init__()
        self.pausa_solicitada = threading.Event()


def firma_estimacion():
    """Calcula la identidad del motor y de las funciones que producen medidas.

    Incluye los archivos Python del motor y el código fuente de lectura y
    análisis por fotograma del escritorio. Un cambio impide mezclar medidas
    en una reanudación; no representa la identidad de los originales.
    """
    from . import motor

    archivos = Path(__file__).parent.parent / "bisagra"
    return huella_datos(
        {
            "core": {p.name: huella_archivo(p) for p in archivos.glob("*.py")},
            "frame": inspect.getsource(motor.analizar_fotograma),
            "read": inspect.getsource(motor.leer_verificado),
            "prepared_read": inspect.getsource(motor.leer_preparado),
        }
    )


def huella_codigo():
    """Calcula la huella de los archivos Python del motor y del escritorio."""
    carpetas = [Path(__file__).parent, Path(__file__).parent.parent / "bisagra"]
    return huella_datos(
        {str(p.resolve()): huella_archivo(p) for carpeta in carpetas for p in carpeta.glob("*.py")}
    )


def leer_filas(analisis, cache=None):
    """Lee los bloques confirmados y devuelve sus filas ordenadas por ordinal.

    Una caché opcional reutiliza bloques cuya fecha no cambió. No completa
    cuadros ausentes ni modifica archivos para reconstruir el resultado.
    """
    cache = cache if cache is not None else {}
    resultado = []
    for ruta in sorted(Path(analisis).glob("batch_*.json")):
        marca = ruta.stat().st_mtime_ns
        clave = str(ruta)
        if clave not in cache or cache[clave][0] != marca:
            cache[clave] = (marca, json.loads(ruta.read_text(encoding="utf-8")))
        resultado.extend(cache[clave][1])
    return sorted(resultado, key=lambda r: r["ordinal"])


def abrir_estado(trabajo, cache=None):
    """Reconstruye el estado visible a partir de manifiesto, bloques y decisiones.

    Devuelve medidas originales y efectivas, progreso, segmentos y
    disponibilidad de la comparación. Puede observar un trabajo pausado
    o en curso; no escribe ni vuelve a estimar los cuadros guardados.
    """
    analisis = ruta_analisis(trabajo)
    especificacion = json.loads((analisis / "run.json").read_text(encoding="utf-8"))
    filas = leer_filas(analisis, cache)
    p = analisis / "progress.json"
    estado = leer_progreso(p)
    previsualizacion_disponibles = False
    previsualizacion_ruta = analisis.parent / "preview.json"
    if previsualizacion_ruta.exists() and (analisis.parent / "comparison.mp4").exists():
        previsualizacion = json.loads(previsualizacion_ruta.read_text(encoding="utf-8"))
        previsualizacion_disponibles = (
            previsualizacion.get("layout") == 3
            and previsualizacion.get("run_hash") == especificacion["run_hash"]
            and previsualizacion.get("frames") == len(filas)
            and bool(estado.get("complete"))
        )
        decisions = analisis / "review_decisions.json"
        previsualizacion_disponibles = previsualizacion_disponibles and previsualizacion.get(
            "review_digest"
        ) == (huella_archivo(decisions) if decisions.exists() else None)
    efectiva = aplicar_decisiones(analisis, especificacion, filas)
    # Los avisos temporales también deben verse mientras el trabajo está pausado.
    visible = []
    anterior = None
    anterior_ordinal = None
    for fila in efectiva:
        if anterior_ordinal is not None and fila["ordinal"] != anterior_ordinal + 1:
            anterior = None
        anterior_ordinal = fila["ordinal"]
        if fila.get("status") == "accepted" and fila.get("matrix") is not None:
            desplazamiento = np.asarray(fila["matrix"])[:2, 2]
            dimensiones = fila.get("metadata", {}).get("analysis_shape", [1, 1])
            limite = especificacion["calibration"]["profile"]["settings"][
                "temporal_jump_warning_fraction"
            ] * np.hypot(*dimensiones)
            if (
                anterior is not None
                and np.linalg.norm(desplazamiento - anterior) > limite
                and "large_physical_jump_verify_segment" not in fila.get("warnings", [])
            ):
                fila = copy.deepcopy(fila)
                fila.setdefault("warnings", []).append("large_physical_jump_verify_segment")
            anterior = desplazamiento
        visible.append(fila)
    efectiva = visible
    segmentos = (
        segmentar_registros(efectiva, especificacion["calibration"]["profile"]["settings"])[
            "segments"
        ]
        if efectiva
        else []
    )
    return {
        "job": str(analisis.parent),
        "run": str(analisis),
        "spec": especificacion,
        "rows": efectiva,
        "raw_rows": filas,
        "segments": segmentos,
        "fps": especificacion.get("execution", {}).get("preview_fps", 18),
        "progress": estado,
        "complete": bool(estado.get("complete")),
        "paused": estado.get("state") == "paused",
        "preview_available": previsualizacion_disponibles,
    }


def agrupar_tramos(filas):
    """Agrupa filas por ordinales consecutivos, conservando los huecos entre tramos."""
    grupos = []
    for fila in sorted(filas, key=lambda r: r["ordinal"]):
        if not grupos or fila["ordinal"] != grupos[-1][-1]["ordinal"] + 1:
            grupos.append([])
        grupos[-1].append(fila)
    return grupos


def leer_progreso(ruta):
    # Es un resumen regenerable; los bloques confirmados son la fuente del avance.
    """Lee un resumen de avance o devuelve vacío si falta o quedó incompleto."""
    try:
        estado = json.loads(Path(ruta).read_text(encoding="utf-8"))
        return estado if isinstance(estado, dict) else {}
    except (FileNotFoundError, ValueError):
        return {}


def congelar_avance(trabajo, destino, indice_tramo=0):
    """Copia un tramo confirmado a un trabajo independiente para entrega parcial.

    Elige el tramo por su índice entre los grupos consecutivos. Genera una
    identidad nueva y copia solo las decisiones de sus cuadros, conservando
    las medidas. Exige un destino nuevo fuera de los originales.
    """
    estado = abrir_estado(trabajo)
    grupos = agrupar_tramos(estado["raw_rows"])
    if not grupos:
        raise ValueError("Todavía no hay bloques guardados para exportar.")
    seleccionados = grupos[indice_tramo]
    especificacion = estado["spec"]
    salida = destino_seguro(destino, especificacion["source_root"])
    if salida.exists():
        raise FileExistsError("El avance necesita una carpeta nueva.")
    salida.mkdir(parents=True)
    analisis = salida / "analysis"
    analisis.mkdir()
    shutil.copytree(Path(estado["job"]) / "calibration", salida / "calibration")
    congelado = {
        **especificacion,
        "selection": {"start": seleccionados[0]["ordinal"], "count": len(seleccionados), "step": 1},
        "snapshot": {
            "parent_run_hash": especificacion["run_hash"],
            "parent_job": estado["job"],
            "parent_selected": estado["progress"].get(
                "selected", especificacion["selection"]["count"]
            ),
            "partial_delivery": not estado["complete"],
            "first_file": seleccionados[0]["source"]["name"],
            "last_file": seleccionados[-1]["source"]["name"],
        },
    }
    congelado.pop("run_hash", None)
    congelado["run_hash"] = huella_datos(congelado)
    guardar_json_atomico(analisis / "run.json", congelado)
    for i in range(0, len(seleccionados), 32):
        guardar_json_atomico(analisis / f"batch_{i // 32:06d}.json", seleccionados[i : i + 32])
    guardar_json_atomico(
        analisis / "progress.json",
        {
            "complete": True,
            "state": "snapshot",
            "processed": len(seleccionados),
            "selected": len(seleccionados),
        },
    )
    # Copiar solo las decisiones del tramo y asociarlas a la nueva firma del subconjunto.
    p = Path(estado["run"]) / "review_decisions.json"
    if p.exists():
        decisions = json.loads(p.read_text(encoding="utf-8"))
        nombres = {r["source"]["name"] for r in seleccionados}
        decisions["history"] = [d for d in decisions["history"] if d["frame"] in nombres]
        decisions["run_hash"] = congelado["run_hash"]
        guardar_json_atomico(analisis / "review_decisions.json", decisions)
    return str(salida)


@contextmanager
def bloqueo_escritura(analisis):
    # El sistema libera este cerrojo incluso si el proceso termina abruptamente.
    # El archivo permanece para que dos procesos nunca bloqueen archivos distintos.
    """Mantiene un único escritor del análisis durante el bloque with.

    Combina un cerrojo del sistema con un archivo de propietario. Un cierre
    abrupto libera el cerrojo; la recuperación verifica el proceso anterior
    antes de retirar su marca. Lanza ValueError si no puede garantizarlo.
    """
    with (Path(analisis) / ".writer.guard").open("a+b") as guardia:
        if guardia.seek(0, 2) == 0:
            guardia.write(b"0")
            guardia.flush()
        guardia.seek(0)
        try:
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(guardia.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(guardia, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            raise ValueError(
                "Otro proceso está analizando este trabajo. Páusalo o ciérralo antes de reanudar."
            ) from error
        ruta = Path(analisis) / ".writer.lock"
        identificador = uuid.uuid4().hex
        try:
            if ruta.exists():
                try:
                    propietario = json.loads(ruta.read_text(encoding="utf-8"))["pid"]
                except (ValueError, KeyError, TypeError) as error:
                    raise ValueError(
                        "No se puede verificar el bloqueo anterior del análisis. Conserva los archivos y revisa .writer.lock antes de continuar."
                    ) from error
                if proceso_activo(propietario):
                    raise ValueError(
                        "El proceso del análisis anterior sigue activo. Páusalo o ciérralo antes de reanudar."
                    )
                ruta.unlink()
            with ruta.open("x", encoding="utf-8") as f:
                json.dump({"pid": os.getpid(), "token": identificador}, f)
            try:
                yield
            finally:
                if ruta.exists() and json.loads(ruta.read_text()).get("token") == identificador:
                    ruta.unlink()
        finally:
            guardia.seek(0)
            if os.name == "nt":
                msvcrt.locking(guardia.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(guardia, fcntl.LOCK_UN)


def proceso_activo(pid):
    """Comprueba si un PID sigue vivo sin enviar señales de terminación."""
    if type(pid) is not int or pid <= 0:
        raise ValueError("El bloqueo contiene un identificador de proceso inválido.")
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        sistema = ctypes.WinDLL("kernel32", use_last_error=True)
        sistema.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        sistema.OpenProcess.restype = wintypes.HANDLE
        sistema.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        sistema.WaitForSingleObject.restype = wintypes.DWORD
        sistema.CloseHandle.argtypes = [wintypes.HANDLE]
        sistema.CloseHandle.restype = wintypes.BOOL
        proceso = sistema.OpenProcess(0x00100000, False, pid)
        if not proceso:
            if ctypes.get_last_error() == 87:
                return False
            raise ValueError(
                "No se pudo comprobar si el proceso anterior terminó. Cierra la otra instancia antes de reanudar."
            )
        try:
            estado = sistema.WaitForSingleObject(proceso, 0)
            if estado not in (0, 258):
                raise ValueError("No se pudo comprobar el estado del proceso anterior.")
            return estado == 258
        finally:
            sistema.CloseHandle(proceso)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def validar_medidas_guardadas(analisis, especificacion, archivos):
    """Comprueba que los bloques guardados coincidan con selección e inventario.

    Detiene la reanudación ante bloques dañados, duplicados o identidades
    incompatibles. No elimina medidas para intentar recuperar un trabajo.
    """
    inicio = especificacion["selection"]["start"]
    fin = inicio + especificacion["selection"]["count"]
    vistos = set()
    for ruta in sorted(Path(analisis).glob("batch_*.json")):
        try:
            filas = json.loads(ruta.read_text(encoding="utf-8"))
            if not isinstance(filas, list):
                raise ValueError("El bloque no es una lista de medidas.")
            for fila in filas:
                indice = fila["ordinal"]
                if type(indice) is not int or not inicio <= indice < fin or indice in vistos:
                    raise ValueError("Índice repetido o fuera del tramo.")
                if fila["source"] != archivos[indice]:
                    raise ValueError("La medida no corresponde al original guardado.")
                if fila["status"] not in ("accepted", "review"):
                    raise ValueError("Estado de medida inválido.")
                if fila["status"] == "accepted":
                    for clave in ("matrix", "matrix_source_to_reference_original"):
                        matriz = np.asarray(fila[clave], dtype=float)
                        if matriz.shape != (3, 3) or not np.isfinite(matriz).all():
                            raise ValueError("Matriz de corrección inválida.")
                vistos.add(indice)
        except (ValueError, KeyError, TypeError, IndexError) as error:
            raise ValueError(
                f"El bloque {ruta.name} contiene medidas dañadas o incompatibles. Se conservó sin modificar; revísalo antes de reanudar."
            ) from error


def iniciar_trabajo(
    propuesta,
    seleccionados,
    salida,
    tareas,
    fps,
    equipo,
    progreso,
    control,
    crear_previsualizacion=True,
    previsualizacion_en_vivo=False,
):
    """Crea un trabajo calibrado y coordina su primera ejecución recuperable.

    Recibe propuesta, índices de anclas elegidas, destino, concurrencia,
    cadencia de la vista, equipo y controles de progreso/cancelación.
    Congela fuentes y configuración antes de calcular las medidas.
    """
    from . import motor

    motor.comprobar_cancelacion(control)
    salida = destino_seguro(salida, propuesta["root"])
    if salida.exists():
        raise FileExistsError("Cada análisis necesita una carpeta nueva.")
    referencias = [propuesta["proposals"][i]["anchor"] for i in seleccionados]
    if not referencias:
        raise ValueError("Selecciona al menos una referencia fiable.")
    archivos = inventario_fuente(
        {"source_root": propuesta["root"], "source_files": propuesta["files"]}
    )
    if (
        propuesta["start"] < 0
        or propuesta["count"] < 1
        or propuesta["start"] + propuesta["count"] > len(archivos)
    ):
        raise ValueError("El tramo debe estar dentro de la secuencia.")
    salida.mkdir(parents=True)
    ref = propuesta["reference_index"]
    motor.leer_verificado(propuesta["root"], archivos[ref])
    perfil = {
        "film_format": propuesta["format"],
        "anchors": referencias,
        "settings": {"model": "physical-auto"},
        "preparacion_imagen": propuesta.get("preparacion_imagen"),
    }
    if propuesta.get("reference_selection") is not None:
        perfil["preparacion_referencias"] = propuesta["reference_selection"]
    calibrar(Path(propuesta["root"]) / archivos[ref]["name"], perfil, salida / "calibration")
    cal, _, _, _ = cargar_calibracion(salida / "calibration")
    analisis = salida / "analysis"
    analisis.mkdir()
    especificacion = {
        "engine_version": "bisagra-0.1",
        "session_schema": 2,
        "source_root": propuesta["root"],
        "source_files": archivos,
        "source_inventory_digest": huella_datos(archivos),
        "source_inventory_count": len(archivos),
        "selection": {"start": propuesta["start"], "count": propuesta["count"], "step": 1},
        "calibration": cal,
        "estimation_signature": firma_estimacion(),
        "engine_code_digest": huella_codigo(),
        "execution": {
            "workers": tareas,
            "hardware": equipo,
            "preview_fps": fps,
            "preview_enabled": crear_previsualizacion,
            "live_preview_enabled": previsualizacion_en_vivo,
            "reference_index": ref,
            "order": "reference block, toward start, toward end; independent fixed-reference estimates",
        },
    }
    especificacion["run_hash"] = huella_datos(especificacion)
    guardar_json_atomico(analisis / "run.json", especificacion)
    guardar_json_atomico(
        analisis / "progress.json",
        {"processed": 0, "selected": propuesta["count"], "complete": False, "state": "running"},
    )
    return continuar_trabajo(salida, tareas, progreso, control)


def continuar_en_copia(trabajo, destino, tareas, progreso, control, pause_on_copy=False):
    """Clona un trabajo compatible y continúa en un destino nuevo.

    Conserva el trabajo de origen y sus decisiones. Comprueba inventario
    y firma de estimación antes de reanudar la copia.
    """
    estado = abrir_estado(trabajo)
    especificacion = estado["spec"]
    fuente = Path(estado["job"])
    salida = destino_seguro(destino, especificacion["source_root"])
    if salida.exists():
        raise FileExistsError("La continuación necesita una carpeta nueva.")
    inventario_fuente(especificacion)
    if especificacion.get("estimation_signature") != firma_estimacion():
        raise ValueError(
            "Cambió el motor de estimación. Crea otro análisis; no se mezclan versiones."
        )
    salida.mkdir(parents=True)
    shutil.copytree(fuente / "calibration", salida / "calibration")
    analisis = salida / "analysis"
    analisis.mkdir()
    padre = especificacion["run_hash"]
    especificacion = {
        **especificacion,
        "session_schema": 2,
        "estimation_signature": firma_estimacion(),
        "resumed_parent_run_hash": padre,
        "resumed_parent_job": str(fuente),
        "resumed_parent_code_digest": especificacion.get("engine_code_digest"),
        "engine_code_digest": huella_codigo(),
    }
    especificacion.pop("run_hash", None)
    especificacion["run_hash"] = huella_datos(especificacion)
    guardar_json_atomico(analisis / "run.json", especificacion)
    inicio = especificacion["selection"]["start"]
    grupos = {}
    for fila in estado["raw_rows"]:
        grupos.setdefault((fila["ordinal"] - inicio) // 32, []).append(fila)
    for block, filas in grupos.items():
        guardar_json_atomico(analisis / f"batch_{block:06d}.json", filas)
    for nombre in ("preview_parts", "preview_parts_color"):
        if (fuente / nombre).exists():
            shutil.copytree(fuente / nombre, salida / nombre)
    decisions = fuente / "analysis" / "review_decisions.json"
    if decisions.exists():
        datos = json.loads(decisions.read_text(encoding="utf-8"))
        datos["run_hash"] = especificacion["run_hash"]
        guardar_json_atomico(analisis / "review_decisions.json", datos)
    guardar_json_atomico(
        analisis / "progress.json",
        {
            **estado["progress"],
            "processed": len(estado["raw_rows"]),
            "selected": estado["progress"].get("selected", especificacion["selection"]["count"]),
            "complete": False,
            "state": "paused",
        },
    )
    if pause_on_copy:
        return abrir_estado(salida)
    return continuar_trabajo(salida, tareas, progreso, control)


def continuar_trabajo(trabajo, tareas, progreso, control):
    """Reanuda un trabajo con exclusión de otros escritores y estado recuperable."""
    with bloqueo_escritura(ruta_analisis(trabajo)):
        return _continuar_trabajo(trabajo, tareas, progreso, control)


def _continuar_trabajo(trabajo, tareas, progreso, control):
    """Calcula bloques pendientes y confirma medidas antes de actualizar el avance.

    La cancelación conserva únicamente filas duraderas; el bloque parcial
    se vuelve a calcular al reanudar. Los fallos de vistas regenerables se
    registran sin invalidar las medidas físicas ya calculadas.
    """
    from . import motor, previsualizacion
    from .exportacion import ejecutar_comando

    cv2.setNumThreads(1)
    analisis = ruta_analisis(trabajo)
    salida = analisis.parent
    especificacion = json.loads((analisis / "run.json").read_text(encoding="utf-8"))
    if especificacion.get("estimation_signature") != firma_estimacion():
        raise ValueError(
            "Cambió el motor: no se puede continuar mezclando estimaciones. Conserva este trabajo y crea otro análisis con el motor actual."
        )
    raiz = especificacion["source_root"]
    archivos = inventario_fuente(especificacion)
    cal, perfil, referencia, plantillas = cargar_calibracion(salida / "calibration")
    from bisagra.detectores import preparar_referencia

    cal = {
        **cal,
        "_prepared_anchors": [
            preparar_referencia(t, a) for a, t in zip(cal["anchors"], plantillas)
        ],
    }
    inicio, cantidad = especificacion["selection"]["start"], especificacion["selection"]["count"]
    ref = especificacion["execution"]["reference_index"]
    fps = especificacion["execution"]["preview_fps"]
    equipo = especificacion["execution"]["hardware"]
    crear_previsualizacion = especificacion["execution"].get("preview_enabled", True)
    previsualizacion_en_vivo = especificacion["execution"].get("live_preview_enabled", False)
    validar_medidas_guardadas(analisis, especificacion, archivos)
    aplicar_decisiones(analisis, especificacion, leer_filas(analisis))
    # Solo descarta escrituras sin confirmar; los bloques JSON guardados se conservan.
    temporales = [
        analisis / "progress.json.tmp",
        analisis / "segments.json.tmp",
        salida / "comparison.writing.mp4",
    ]
    temporales.extend(analisis.glob("batch_*.json.tmp"))
    temporales.extend((salida / "preview_parts_color").glob("*.writing.mp4"))
    for temporal in temporales:
        temporal.unlink(missing_ok=True)
    medidos = {r["ordinal"]: r for r in leer_filas(analisis)}
    partes = salida / "preview_parts_color"
    partes.mkdir(exist_ok=True)
    anterior_estado = leer_progreso(analisis / "progress.json")
    transcurrido_antes = anterior_estado.get("elapsed_seconds", 0)
    instante = time.perf_counter()
    terminado_antes = len(medidos)
    estado = "running"
    hilo_tiempos = {}
    encode_seconds = 0.0
    codificar_trabajos = []
    previsualizacion_failed = threading.Event()
    previsualizacion_errors = list(anterior_estado.get("preview_errors", []))
    ultima_vista = 0.0
    if previsualizacion_errors:
        previsualizacion_failed.set()

    def checkpoint(status):
        transcurrido = time.perf_counter() - instante
        cadencia = (len(medidos) - terminado_antes) / max(0.001, transcurrido)
        guardar_json_atomico(
            analisis / "progress.json",
            {
                "state": status,
                "complete": status == "complete",
                "processed": len(medidos),
                "selected": cantidad,
                "accepted": sum(r["status"] == "accepted" for r in medidos.values()),
                "elapsed_seconds": transcurrido_antes + transcurrido,
                "frames_per_second": cadencia,
                "eta_seconds": (cantidad - len(medidos)) / cadencia if cadencia > 0 else None,
                "workers": tareas,
                "thread_stage_seconds": hilo_tiempos,
                "encoding_seconds": encode_seconds,
                "preview_enabled": crear_previsualizacion,
                "preview_state": "failed"
                if previsualizacion_failed.is_set()
                else ("enabled" if crear_previsualizacion else "disabled"),
                "preview_errors": previsualizacion_errors,
            },
        )

    def encode(block, pending):
        parte = partes / f"{block:06d}.mp4"
        temporal = partes / f"{block:06d}.writing.mp4"
        video = None
        t = time.perf_counter()
        try:
            if previsualizacion_failed.is_set():
                return 0.0
            video = motor.Video(temporal, pending[0][1].shape, fps, equipo, control=control)
            for _, par in pending:
                motor.comprobar_cancelacion(control)
                video.write(par)
            video.close()
            video = None
            os.replace(temporal, parte)
        except InterruptedError:
            raise
        except Exception as error:
            previsualizacion_failed.set()
            previsualizacion_errors.append(
                {"block": block, "encoder": equipo["encoder"], "error": str(error)}
            )
        finally:
            if video:
                video.close(abort=True)
            temporal.unlink(missing_ok=True)
        return time.perf_counter() - t

    def recoger_resultado():
        nonlocal encode_seconds
        encode_seconds += codificar_trabajos.pop(0).result()

    checkpoint("running")
    conteo = getattr(control, "al_contar_fotogramas", None)
    if conteo:
        conteo(len(medidos), cantidad)
    try:
        with (
            ThreadPoolExecutor(max_workers=tareas) as grupo_tareas,
            ThreadPoolExecutor(max_workers=1) as grupo_video,
        ):
            for block, indices in motor.bloques_referencia(inicio, cantidad, ref):
                motor.comprobar_cancelacion(control)
                if len(codificar_trabajos) >= 2:
                    recoger_resultado()
                parte = partes / f"{block:06d}.mp4"
                tiene_parte = parte.exists() and all(i in medidos for i in indices)
                if tiene_parte and crear_previsualizacion and not previsualizacion_failed.is_set():
                    # Una ejecución interrumpida puede dejar un archivo sin cabecera MP4 finalizada.
                    try:
                        comprobacion = json.loads(
                            ejecutar_comando(
                                [
                                    ejecutable("ffprobe"),
                                    "-v",
                                    "error",
                                    "-count_frames",
                                    "-select_streams",
                                    "v:0",
                                    "-show_entries",
                                    "stream=nb_read_frames,width,height",
                                    "-of",
                                    "json",
                                    str(parte),
                                ],
                                control,
                                15,
                            )
                        )
                        flujo = comprobacion["streams"][0]
                        alto = round(referencia.shape[0] * 720 / referencia.shape[1] / 2) * 2 + 36
                        tiene_parte = (
                            int(flujo["nb_read_frames"]) == len(indices)
                            and flujo["width"] == 1440
                            and flujo["height"] == alto
                        )
                    except (ValueError, RuntimeError, KeyError, IndexError):
                        tiene_parte = False
                faltante = [i for i in indices if i not in medidos]
                pending = []
                trabajos = (
                    (
                        raiz,
                        archivos[i],
                        i,
                        cal,
                        perfil,
                        referencia,
                        plantillas,
                        control,
                        previsualizacion_en_vivo
                        or (crear_previsualizacion and not previsualizacion_failed.is_set()),
                    )
                    for i in faltante
                )
                for fila, par in mapear_acotado(
                    grupo_tareas, motor.analizar_fotograma, trabajos, tareas * 2
                ):
                    motor.comprobar_cancelacion(control)
                    medidos[fila["ordinal"]] = fila
                    if conteo:
                        conteo(len(medidos), cantidad)
                    for nombre, segundos in fila.get("timings", {}).items():
                        hilo_tiempos[nombre] = hilo_tiempos.get(nombre, 0) + segundos
                    if par is not None:
                        pending.append((fila, par))
                        if previsualizacion_en_vivo:
                            from .previsualizacion import guardar_par

                            # Los fallos de una vista regenerable no invalidan las medidas de estabilización.
                            try:
                                guardar_par(salida, fila, par)
                            except OSError:
                                pass
                        mostrar = getattr(control, "al_previsualizar", None)
                        ahora = time.monotonic()
                        if mostrar and ahora - ultima_vista >= 0.5:
                            mostrar({"job": str(salida), "row": fila, "image": par})
                            ultima_vista = ahora
                    progreso(
                        len(medidos) / cantidad * 95,
                        f"{len(medidos):,}/{cantidad:,} medidos · {tareas} tareas",
                    )
                    if (
                        getattr(control, "pausa_solicitada", None) is not None
                        and control.pausa_solicitada.is_set()
                    ):
                        break
                bloque = sorted(
                    (medidos[i] for i in indices if i in medidos), key=lambda r: r["ordinal"]
                )
                guardar_json_atomico(analisis / f"batch_{block:06d}.json", bloque)
                if (
                    getattr(control, "pausa_solicitada", None) is not None
                    and control.pausa_solicitada.is_set()
                ):
                    while codificar_trabajos:
                        recoger_resultado()
                    estado = "paused"
                    checkpoint(estado)
                    return abrir_estado(salida)
                if (
                    crear_previsualizacion
                    and not previsualizacion_failed.is_set()
                    and not tiene_parte
                ):
                    generado = {r["ordinal"] for r, _ in pending}
                    for i in indices:
                        if i not in generado:
                            motor.comprobar_cancelacion(control)
                            pending.append(
                                (
                                    medidos[i],
                                    previsualizacion.par_original(
                                        raiz, medidos[i], referencia.shape
                                    ),
                                )
                            )
                    pending.sort(key=lambda item: item[0]["ordinal"])
                    codificar_trabajos.append(grupo_video.submit(encode, block, pending))
                checkpoint("running")
                if (
                    getattr(control, "pausa_solicitada", None) is not None
                    and control.pausa_solicitada.is_set()
                ):
                    while codificar_trabajos:
                        recoger_resultado()
                    estado = "paused"
                    checkpoint(estado)
                    return abrir_estado(salida)
            while codificar_trabajos:
                recoger_resultado()
        filas = sorted(medidos.values(), key=lambda r: r["ordinal"])
        anterior = None
        for fila in filas:
            if fila["status"] == "accepted":
                desplazamiento = np.asarray(fila["matrix"])[:2, 2]
                if anterior is not None and np.linalg.norm(desplazamiento - anterior) > perfil[
                    "settings"
                ]["temporal_jump_warning_fraction"] * np.hypot(*referencia.shape):
                    if "large_physical_jump_verify_segment" not in fila["warnings"]:
                        fila["warnings"].append("large_physical_jump_verify_segment")
                anterior = desplazamiento
        for i in range(0, len(filas), 32):
            guardar_json_atomico(analisis / f"batch_{i // 32:06d}.json", filas[i : i + 32])
        if crear_previsualizacion and not previsualizacion_failed.is_set():
            concatenacion = partes / "concat.txt"
            concatenacion.write_text(
                "".join(
                    f"file '{k:06d}.mp4'\nduration {min(32, cantidad - k * 32) / fps:.12f}\n"
                    for k in range((cantidad + 31) // 32)
                ),
                encoding="utf-8",
            )
            temporal = salida / "comparison.writing.mp4"
            progreso(97, "Uniendo los bloques de comparación…")
            try:
                ejecutar_comando(
                    [
                        equipo["ffmpeg"],
                        "-v",
                        "error",
                        "-nostdin",
                        "-y",
                        "-f",
                        "concat",
                        "-safe",
                        "1",
                        "-i",
                        str(concatenacion),
                        "-c",
                        "copy",
                        "-movflags",
                        "+faststart",
                        str(temporal),
                    ],
                    control,
                    3600,
                )
                os.replace(temporal, salida / "comparison.mp4")
                guardar_json_atomico(
                    salida / "preview.json",
                    {
                        "layout": 3,
                        "fps": fps,
                        "frames": len(filas),
                        "encoder": equipo["encoder"],
                        "run_hash": especificacion["run_hash"],
                    },
                )
            except InterruptedError:
                raise
            except Exception as error:
                previsualizacion_failed.set()
                previsualizacion_errors.append({"stage": "join", "error": str(error)})
                temporal.unlink(missing_ok=True)
        guardar_json_atomico(
            analisis / "segments.json", segmentar_registros(filas, perfil["settings"])
        )
        estado = "complete"
        checkpoint(estado)
        progreso(
            100,
            "Análisis terminado; comparación pendiente por fallo del codificador."
            if previsualizacion_failed.is_set()
            else "Análisis terminado; resultados guardados.",
        )
        if crear_previsualizacion and not previsualizacion_failed.is_set():
            for p in partes.iterdir():
                p.unlink()
            partes.rmdir()
        return abrir_estado(salida)
    except InterruptedError:
        estado = "stopped"
        raise
    except Exception:
        estado = "failed"
        raise
    finally:
        if estado not in ("complete", "paused"):
            # Conservar filas confirmadas; recalcular el bloque parcial al reanudar.
            medidos = {r["ordinal"]: r for r in leer_filas(analisis)}
            checkpoint(estado)


def preparar_video(trabajo, encoder, progreso, control):
    """Regenera la comparación de diagnóstico usando las medidas guardadas.

    No llama al estimador. Comprueba que el tramo sea continuo y mantiene
    el bloqueo de escritura durante la generación del vídeo.
    """
    from . import motor, previsualizacion
    from .exportacion import ruta_verificada

    estado = abrir_estado(trabajo)
    analisis = Path(estado["run"])
    salida = analisis.parent
    especificacion = estado["spec"]
    filas = estado["rows"]
    decisions = analisis / "review_decisions.json"
    revision_digest = huella_archivo(decisions) if decisions.exists() else None
    if not estado["complete"] or not filas:
        raise ValueError(
            "Congela un avance continuo o termina el análisis antes de preparar su vídeo."
        )
    if len(agrupar_tramos(filas)) != 1:
        raise ValueError(
            "Elige un avance continuo; no se concatenan huecos como si estuvieran medidos."
        )
    if encoder not in ("libx264", "h264_nvenc"):
        raise ValueError("Selecciona CPU o NVENC explícitamente.")
    equipo = {
        **especificacion.get("execution", {}).get("hardware", {}),
        "ffmpeg": ejecutable("ffmpeg"),
        "encoder": encoder,
    }
    fps = estado["fps"]
    dimensiones = especificacion["calibration"]["reference_meta"]["analysis_shape"]
    temporal = salida / ("comparison-" + uuid.uuid4().hex + ".writing.mp4")
    video = None
    with bloqueo_escritura(analisis):
        try:
            for i, fila in enumerate(filas):
                motor.comprobar_cancelacion(control)
                ruta_verificada(especificacion["source_root"], fila)
                par = previsualizacion.par_guardado(salida, fila)
                if par is None:
                    par = previsualizacion.par_original(
                        especificacion["source_root"], fila, dimensiones
                    )
                if video is None:
                    video = motor.Video(temporal, par.shape, fps, equipo, control=control)
                video.write(par)
                progreso(
                    round((i + 1) / len(filas) * 98),
                    f"Comparación {encoder}: {i + 1}/{len(filas)} · matrices reutilizadas",
                )
            video.close()
            video = None
            from .exportacion import ejecutar_comando

            comprobacion = json.loads(
                ejecutar_comando(
                    [
                        ejecutable("ffprobe"),
                        "-v",
                        "error",
                        "-count_frames",
                        "-show_streams",
                        "-of",
                        "json",
                        str(temporal),
                    ],
                    control,
                )
            )["streams"][0]
            from fractions import Fraction

            if int(comprobacion["nb_read_frames"]) != len(filas) or Fraction(
                comprobacion["avg_frame_rate"]
            ) != Fraction(str(fps)):
                raise ValueError("La comparación no conserva cadencia/cantidad de cuadros.")
            if (huella_archivo(decisions) if decisions.exists() else None) != revision_digest:
                raise ValueError(
                    "Las revisiones cambiaron al preparar el vídeo. Vuelve a prepararlo para incluirlas."
                )
            os.replace(temporal, salida / "comparison.mp4")
            guardar_json_atomico(
                salida / "preview.json",
                {
                    "layout": 3,
                    "fps": fps,
                    "frames": len(filas),
                    "encoder": encoder,
                    "run_hash": especificacion["run_hash"],
                    "review_digest": revision_digest,
                },
            )
            progreso_estado = estado["progress"]
            progreso_estado.update(preview_state="ready", preview_errors=[])
            guardar_json_atomico(analisis / "progress.json", progreso_estado)
            progreso(100, "Comparación preparada sin repetir la estimación.")
            return abrir_estado(salida)
        finally:
            if video:
                video.close(abort=True)
            temporal.unlink(missing_ok=True)
