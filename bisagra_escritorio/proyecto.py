"""Persistencia del formato de proyecto .bisagra."""

import base64
import copy
import json
import re
import shutil
import tempfile
from functools import lru_cache
from pathlib import Path

from bisagra.entrada_salida import (
    destino_seguro,
    guardar_json_atomico,
    huella_archivo,
    huella_datos,
    inventario_fuente,
)

ESQUEMA = 1


@lru_cache(maxsize=65536)
def _huella_original(ruta, tamano, fecha, cambio):
    """Reutiliza huellas entre guardados mientras el archivo conserva sus atributos."""
    return huella_archivo(ruta)


def guardar(ruta, configuracion, trabajo=None):
    """Guarda configuración y una copia transportable del análisis en .bisagra.

    Normaliza rutas en una copia de la configuración y devuelve la ruta
    absoluta guardada. Incorpora medidas, revisiones, calibración y huellas
    de originales; las fotos y vistas regenerables permanecen fuera. Rechaza
    análisis con archivos ausentes, fuentes distintas y destinos
    dentro de los originales; escribe el JSON de forma atómica.
    """
    ruta = Path(ruta).resolve()
    fuente = configuracion.get("source")
    if fuente:
        destino_seguro(ruta, fuente)
    if ruta.suffix.lower() != ".bisagra":
        raise ValueError("Usa la extensión .bisagra para el proyecto.")
    configuracion = dict(configuracion)
    if fuente:
        configuracion["source"] = str(Path(fuente).resolve())
    if trabajo:
        carpeta = Path(trabajo)
        especificacion = (
            carpeta / "run.json"
            if (carpeta / "run.json").exists()
            else carpeta / "analysis" / "run.json"
        )
        if not especificacion.exists():
            raise ValueError(
                "No se pudo incorporar la estabilización: falta el análisis. "
                "El proyecto anterior se conserva. Recupera la carpeta del análisis antes de guardar."
            )
        if especificacion.exists() and configuracion.get("source") != str(
            Path(json.loads(especificacion.read_text(encoding="utf-8"))["source_root"]).resolve()
        ):
            raise ValueError(
                "La fuente seleccionada difiere del análisis abierto. Crea otro proyecto o vuelve a la fuente de ese trabajo."
            )
    datos = {
        "aplicacion": "bisagra",
        "version": ESQUEMA,
        "configuracion": configuracion,
        "trabajo": str(Path(trabajo).resolve()) if trabajo else None,
    }
    if trabajo:
        analisis = especificacion.parent
        raiz = analisis.parent if analisis.name == "analysis" else analisis
        spec = json.loads(especificacion.read_text(encoding="utf-8"))
        archivos = inventario_fuente(spec)
        if "source_files" not in spec:
            spec["source_files"] = archivos
            spec["source_inventory_count"] = len(archivos)
        rutas = list(analisis.glob("batch_*.json"))
        rutas += [analisis / n for n in ("run.json", "progress.json", "review_decisions.json")]
        rutas += [
            raiz / "calibration" / n for n in ("calibration.json", "templates.npz", "anchors.png")
        ]
        rutas += [raiz / "export_settings.json"]
        rutas += [
            p
            for p in (raiz / "exportaciones").glob("v*.json")
            if re.fullmatch(r"v[0-9]+\.json", p.name)
        ]
        adjuntos = {}
        for p in rutas:
            if p.is_file():
                nombre = (
                    ("analysis/" + p.name)
                    if p.parent == analisis
                    else p.relative_to(raiz).as_posix()
                )
                adjuntos[nombre] = base64.b64encode(p.read_bytes()).decode("ascii")
        adjuntos["analysis/run.json"] = base64.b64encode(
            json.dumps(spec, ensure_ascii=False).encode("utf-8")
        ).decode("ascii")
        filas = sum(
            len(json.loads(base64.b64decode(contenido)))
            for nombre, contenido in adjuntos.items()
            if nombre.startswith("analysis/batch_")
        )
        progreso = json.loads(base64.b64decode(adjuntos.get("analysis/progress.json", "e30=")))
        if filas < progreso.get("processed", 0) or (
            progreso.get("complete") and filas < progreso.get("selected", filas)
        ):
            raise ValueError(
                "Faltan medidas del análisis. No se guardó el proyecto; "
                "la copia anterior se conserva."
            )
        if filas and not {"calibration/calibration.json", "calibration/templates.npz"}.issubset(
            adjuntos
        ):
            raise ValueError("Falta la calibración del análisis. No se guardó el proyecto.")
        huellas = {}
        for f in archivos:
            p = Path(spec["source_root"]) / f["name"]
            atributos = p.stat()
            huellas[f["name"]] = _huella_original(
                str(p.resolve()), atributos.st_size, atributos.st_mtime_ns, atributos.st_ctime_ns
            )
            despues = p.stat()
            if (despues.st_size, despues.st_mtime_ns, despues.st_ctime_ns) != (
                atributos.st_size,
                atributos.st_mtime_ns,
                atributos.st_ctime_ns,
            ):
                raise ValueError("El original cambió durante el guardado: " + f["name"])
        datos["estabilizacion"] = {
            "archivos": adjuntos,
            "originales_sha256": huellas,
            "fotogramas_guardados": filas,
        }
    ruta.parent.mkdir(parents=True, exist_ok=True)
    guardar_json_atomico(ruta, datos)
    return str(ruta)


def cargar(ruta):
    """Lee un proyecto .bisagra y valida su aplicación, versión y estructura.

    No escribe ni comprueba todavía la disponibilidad de los originales.
    Devuelve los datos con job como campo de acceso al trabajo para el
    escritorio; la recuperación de una ruta ausente corresponde a la sesión.
    """
    ruta = Path(ruta).resolve()
    if ruta.suffix.lower() != ".bisagra":
        raise ValueError("Selecciona un proyecto .bisagra.")
    datos = json.loads(ruta.read_text(encoding="utf-8"))
    if (
        not isinstance(datos, dict)
        or datos.get("aplicacion") != "bisagra"
        or type(datos.get("version")) is not int
        or datos["version"] != ESQUEMA
    ):
        raise ValueError("Versión de proyecto bisagra no compatible.")
    if not isinstance(datos.get("configuracion"), dict):
        raise ValueError("Configuración de proyecto inválida.")
    if datos.get("trabajo") is not None and not isinstance(datos["trabajo"], str):
        raise ValueError("Ruta de análisis inválida.")
    datos["job"] = datos.get("trabajo")
    if "estabilizacion" in datos:
        paquete = datos["estabilizacion"]
        if not isinstance(paquete, dict) or not isinstance(paquete.get("archivos"), dict):
            raise ValueError("Estabilización incorporada inválida.")
        if "analysis/run.json" not in paquete["archivos"]:
            raise ValueError("Falta el manifiesto de la estabilización incorporada.")
    return datos


def recuperar(datos, destino, fuente=None):
    """Recupera el análisis incorporado o reubica una copia sin tocar el original.

    Al cambiar de carpeta verifica el contenido de todos los originales y
    adapta las fechas del inventario a la copia local. Conserva las matrices
    y el historial de revisión. Nunca escribe dentro de los originales.
    """
    from .revision import ruta_analisis

    datos = copy.deepcopy(datos)
    trabajo = datos.get("job")
    disponible = bool(trabajo and (ruta_analisis(trabajo) / "run.json").is_file())
    if disponible and fuente is None:
        return datos
    paquete = datos.get("estabilizacion")
    if paquete is None:
        if fuente is not None and disponible:
            raise ValueError(
                "Este proyecto solo contiene un vínculo al análisis. Guárdalo de nuevo "
                "en el computador de origen para incorporar la estabilización."
            )
        if fuente is not None:
            datos["configuracion"]["source"] = str(Path(fuente).resolve())
        return datos
    contenidos = {}
    for nombre, contenido in paquete["archivos"].items():
        p = Path(nombre)
        permitido = (
            (
                len(p.parts) == 2
                and p.parts[0] == "analysis"
                and (
                    p.name in {"run.json", "progress.json", "review_decisions.json"}
                    or (p.name.startswith("batch_") and p.suffix == ".json")
                )
            )
            or (
                len(p.parts) == 2
                and p.parts[0] == "exportaciones"
                and re.fullmatch(r"v[0-9]+\.json", p.name) is not None
            )
            or nombre
            in {
                "calibration/calibration.json",
                "calibration/templates.npz",
                "calibration/anchors.png",
                "export_settings.json",
            }
        )
        if not permitido or p.is_absolute() or ".." in p.parts:
            raise ValueError("Archivo no permitido en el proyecto: " + nombre)
        contenidos[nombre] = base64.b64decode(contenido, validate=True)
    spec = json.loads(contenidos["analysis/run.json"])
    raiz = Path(fuente or datos["configuracion"]["source"]).resolve()
    if fuente is not None:
        anteriores = spec.get("source_files")
        huellas = paquete.get("originales_sha256", {})
        if not anteriores or set(huellas) != {f["name"] for f in anteriores}:
            raise ValueError("El proyecto no contiene las huellas de los originales.")
        nuevos = {}
        for entrada in anteriores:
            nombre = entrada["name"]
            p = (raiz / nombre).resolve()
            if p.parent != raiz or not p.is_file():
                raise ValueError("Falta un original en la carpeta seleccionada: " + nombre)
            if p.stat().st_size != entrada["size"] or huella_archivo(p) != huellas[nombre]:
                raise ValueError("La foto no coincide con la del proyecto: " + nombre)
            nuevos[nombre] = {**entrada, "mtime_ns": p.stat().st_mtime_ns}

        def actualizar(valor):
            if isinstance(valor, dict):
                if valor.get("name") in nuevos and "size" in valor and "mtime_ns" in valor:
                    return dict(nuevos[valor["name"]])
                return {k: actualizar(v) for k, v in valor.items()}
            if isinstance(valor, list):
                return [actualizar(v) for v in valor]
            return valor

        for nombre, contenido in list(contenidos.items()):
            if nombre.endswith(".json") and not nombre.startswith("exportaciones/"):
                valor = actualizar(json.loads(contenido))
                if nombre == "analysis/run.json":
                    valor["source_root"] = str(raiz)
                    valor["source_inventory_digest"] = huella_datos(valor["source_files"])
                calibracion = valor.get("calibration") if nombre == "analysis/run.json" else valor
                if isinstance(calibracion, dict) and "reference_file" in calibracion:
                    referencia = calibracion["reference_file"].replace("\\", "/").rsplit("/", 1)[-1]
                    calibracion["reference_file"] = str(raiz / referencia)
                contenidos[nombre] = json.dumps(valor, ensure_ascii=False).encode("utf-8")
    destino = destino_seguro(destino, raiz)
    destino.mkdir(parents=True, exist_ok=True)
    carpeta = Path(tempfile.mkdtemp(prefix="proyecto_", dir=destino))
    try:
        for nombre, contenido in contenidos.items():
            p = carpeta / nombre
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(contenido)
        inventario_fuente(json.loads((carpeta / "analysis/run.json").read_text(encoding="utf-8")))
    except Exception:
        shutil.rmtree(carpeta)
        raise
    datos["job"] = str(carpeta)
    datos["configuracion"]["source"] = str(raiz)
    if fuente is not None:
        zonas = datos["configuracion"].get("busqueda_fisica")
        if isinstance(zonas, dict) and "source" in zonas:
            zonas["source"] = str(raiz)
        datos["configuracion"]["output"] = str(destino)
    return datos
