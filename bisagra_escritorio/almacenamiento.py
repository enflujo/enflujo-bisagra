"""Inventario y limpieza explícita de archivos generados por la aplicación."""

import json
import os
import shutil
from pathlib import Path

from . import proyecto
from .estabilizacion import bloqueo_escritura

CACHES = (".preview_cache", ".motion_preview", "preview_parts", "preview_parts_color")


def enlace(ruta):
    """Detecta enlaces simbólicos y uniones de directorio de Windows."""
    return ruta.is_symlink() or ruta.is_junction()


def archivos(raiz):
    """Itera archivos sin atravesar enlaces; rechaza toda la carpeta si encuentra uno."""
    raiz = Path(raiz)
    if enlace(raiz):
        raise ValueError("La carpeta contiene un enlace; no se limpiará automáticamente.")
    for carpeta, directorios, nombres in os.walk(raiz, followlinks=False):
        for nombre in directorios + nombres:
            ruta = Path(carpeta) / nombre
            if enlace(ruta):
                raise ValueError(
                    "La carpeta contiene enlaces; revisa su contenido antes de limpiarla."
                )
        for nombre in nombres:
            yield Path(carpeta) / nombre


def especificacion(trabajo):
    """Valida un trabajo de escritorio antes de autorizar su limpieza.

    Rechaza rutas enlazadas, manifiestos incompletos y cualquier solapamiento
    con la carpeta de originales. Devuelve el manifiesto del análisis.
    """
    trabajo = Path(trabajo).absolute()
    # No acepta una ruta redirigida a otra carpeta por un enlace o una unión.
    if trabajo.resolve() != trabajo or any(enlace(p) for p in (trabajo, *trabajo.parents)):
        raise ValueError("No se pueden limpiar carpetas enlazadas.")
    analisis = trabajo / "analysis" / "run.json"
    if not analisis.is_file() or enlace(trabajo / "analysis") or enlace(analisis):
        raise ValueError("No es una carpeta de análisis reconocida.")
    datos = json.loads(analisis.read_text(encoding="utf-8"))
    if not isinstance(datos.get("calibration"), dict) or not isinstance(
        datos.get("selection"), dict
    ):
        raise ValueError("El análisis no contiene una configuración válida.")
    fuente = Path(datos["source_root"]).resolve()
    if trabajo == fuente or trabajo in fuente.parents or fuente in trabajo.parents:
        raise ValueError(
            "La carpeta del análisis se solapa con los originales. No se limpiará automáticamente."
        )
    return datos


def inventario(carpetas, proyectos, activo=None):
    """Enumera trabajos, vínculos de proyectos, espacio ocupado y avisos de lectura."""
    enlaces = {}
    candidatos = set()
    advertencias = []
    for ruta in proyectos:
        try:
            datos = proyecto.cargar(ruta)
            trabajo = datos.get("job")
            if trabajo:
                trabajo = str(Path(trabajo).resolve())
                enlaces.setdefault(trabajo, []).append(str(ruta))
                candidatos.add(trabajo)
        except (OSError, ValueError, KeyError, TypeError):
            advertencias.append(f"No se pudo leer el proyecto: {ruta}")
    if activo:
        candidatos.add(str(Path(activo).resolve()))
    for carpeta in carpetas:
        carpeta = Path(carpeta)
        try:
            if (carpeta / "analysis" / "run.json").is_file():
                candidatos.add(str(carpeta.absolute()))
            if carpeta.is_dir():
                candidatos.update(
                    str(p.absolute())
                    for p in carpeta.iterdir()
                    if p.is_dir() and not enlace(p) and (p / "analysis" / "run.json").is_file()
                )
        except OSError:
            advertencias.append(f"No se pudo revisar la carpeta: {carpeta}")
    filas = []
    for trabajo in sorted(candidatos):
        ruta = Path(trabajo)
        try:
            datos = especificacion(ruta)
            total = 0
            cache = 0
            for archivo in archivos(ruta):
                peso = archivo.stat().st_size
                total += peso
                if archivo.relative_to(ruta).parts[0] in CACHES:
                    cache += peso
            progreso = ruta / "analysis" / "progress.json"
            try:
                estado = json.loads(progreso.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                estado = {}
            filas.append(
                {
                    "ruta": trabajo,
                    "total": total,
                    "cache": cache,
                    "proyectos": enlaces.get(trabajo, []),
                    "abierto": bool(activo and ruta.resolve() == Path(activo).resolve()),
                    "estado": "Terminado" if estado.get("complete") else "Incompleto",
                    "fuente": datos["source_root"],
                }
            )
        except (OSError, ValueError, KeyError, TypeError) as error:
            advertencias.append(f"{ruta.name}: {error}")
    return filas, advertencias


def limpiar_cache(trabajo):
    """Elimina solo cachés reconocidas de un trabajo con bloqueo de escritura.

    Valida todos los destinos antes de empezar a borrar y conserva medidas,
    decisiones y originales.
    """
    trabajo = Path(trabajo).absolute()
    especificacion(trabajo)
    with bloqueo_escritura(trabajo / "analysis"):
        destinos = [trabajo / nombre for nombre in CACHES if (trabajo / nombre).exists()]
        # Comprueba todos los destinos antes de empezar a borrar.
        for destino in destinos:
            list(archivos(destino))
        for destino in destinos:
            shutil.rmtree(destino)


def eliminar_analisis(trabajo, activo=None):
    """Elimina un trabajo validado que no sea el activo ni contenga originales.

    Mantiene el cerrojo mientras comprueba y borra su contenido. Rechaza
    enlaces y carpetas ajenas antes de efectuar la eliminación.
    """
    trabajo = Path(trabajo).absolute()
    especificacion(trabajo)
    if activo and trabajo.resolve() == Path(activo).resolve():
        raise ValueError(
            "Este análisis está abierto. Crea o abre otro proyecto antes de eliminarlo."
        )
    list(archivos(trabajo))
    # El cerrojo protege también frente a otra ventana de la aplicación.
    with bloqueo_escritura(trabajo / "analysis"):
        for entrada in trabajo.iterdir():
            if entrada.name == "analysis":
                for dato in entrada.iterdir():
                    if dato.name not in (".writer.lock", ".writer.guard"):
                        if dato.is_dir():
                            shutil.rmtree(dato)
                        else:
                            dato.unlink()
            elif entrada.is_dir():
                shutil.rmtree(entrada)
            else:
                entrada.unlink()
    (trabajo / "analysis" / ".writer.guard").unlink(missing_ok=True)
    (trabajo / "analysis").rmdir()
    trabajo.rmdir()


def tamano(valor):
    """Expresa una cantidad de bytes en unidades legibles para el panel."""
    for unidad in ("B", "KB", "MB", "GB", "TB"):
        if valor < 1024 or unidad == "TB":
            return f"{valor:.1f} {unidad}"
        valor /= 1024
