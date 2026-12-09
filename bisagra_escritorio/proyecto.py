"""Persistencia del formato de proyecto .bisagra."""

import json
from pathlib import Path

from bisagra.entrada_salida import destino_seguro, guardar_json_atomico

ESQUEMA = 1


def guardar(ruta, configuracion, trabajo=None):
    """Guarda la configuración y el vínculo a un trabajo en un archivo .bisagra.

    Normaliza rutas en una copia de la configuración y devuelve la ruta
    absoluta guardada. Si falta el manifiesto del trabajo, guarda la sesión
    sin ese vínculo. Rechaza fuentes distintas, extensiones ajenas y destinos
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
            trabajo = None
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
    return datos
