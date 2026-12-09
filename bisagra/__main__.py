"""Entrada bisagra: argumentos en español y ejecución de órdenes del motor."""

import argparse
import json
from pathlib import Path

from .entrada_salida import guardar_json_atomico, inventario, leer_analisis
from .informe import informe
from .perfiles import FORMATOS, PREDETERMINADOS, validar_perfil
from .proceso import analizar, calibrar
from .representacion import representacion
from .revision import guardar_correccion


class Analizador(argparse.ArgumentParser):
    """Analizador de argumentos con mensajes y ayuda adaptados al español."""

    def format_usage(self):
        return super().format_usage().replace("usage:", "uso:")

    def format_help(self):
        return super().format_help().replace("usage:", "uso:")

    def error(self, mensaje):
        for original, traduccion in [
            ("the following arguments are required:", "faltan los argumentos obligatorios:"),
            ("unrecognized arguments:", "argumentos desconocidos:"),
            ("invalid choice:", "opción inválida:"),
            ("choose from", "elige entre"),
            ("expected one argument", "se esperaba un argumento"),
        ]:
            mensaje = mensaje.replace(original, traduccion)
        super().error(mensaje)


def crear_analizador() -> Analizador:
    """Construye las órdenes y su ayuda sin leer argumentos ni ejecutar tareas."""
    analizador = Analizador(
        description="bisagra · Estabilización de película y revisión de incertidumbre",
        add_help=False,
        usage="%(prog)s orden [opciones]",
    )
    analizador.add_argument("-h", "--ayuda", action="help", help="Mostrar la ayuda y salir")
    analizador._positionals.title = "Órdenes"
    analizador._optionals.title = "Opciones"
    suborden = analizador.add_subparsers(dest="orden", required=True)
    orden = suborden.add_parser("perfil")
    orden.add_argument("--formato", choices=FORMATOS, required=True)
    orden.add_argument(
        "--zona",
        action="append",
        required=True,
        help="Una zona por referencia: x0,y0,x1,y1 entre 0 y 1",
    )
    orden.add_argument("--salida", required=True)
    orden.add_argument(
        "--modelo",
        choices=["traslacion", "rigido-automatico", "fisico-automatico"],
        default="traslacion",
    )
    orden = suborden.add_parser("inspeccionar")
    orden.add_argument("fuente")
    orden.add_argument("--muestras", type=int, default=5)
    orden = suborden.add_parser("calibrar")
    orden.add_argument("--referencia", required=True)
    orden.add_argument("--perfil", required=True)
    orden.add_argument("--salida", required=True)
    orden = suborden.add_parser("analizar")
    orden.add_argument("fuente")
    orden.add_argument("--calibracion", required=True)
    orden.add_argument("--salida", required=True)
    orden.add_argument("--inicio", type=int, default=0)
    orden.add_argument("--cantidad", type=int)
    orden.add_argument("--paso", type=int, default=1)
    orden.add_argument("--reanudar", action="store_true")
    orden = suborden.add_parser("generar")
    orden.add_argument("analisis")
    orden.add_argument("--salida", required=True)
    orden.add_argument("--formato", choices=["previsualizacion", "png16", "tiff16"], required=True)
    orden.add_argument("--limite", type=int)
    orden.add_argument("--correcciones")
    orden = suborden.add_parser("informe")
    orden.add_argument("analisis")
    orden.add_argument("--salida", required=True)
    orden = suborden.add_parser("corregir")
    orden.add_argument("analisis")
    orden.add_argument("--fotograma", required=True)
    orden.add_argument("--dx", type=float, required=True)
    orden.add_argument("--dy", type=float, required=True)
    orden.add_argument("--motivo", required=True)
    orden.add_argument("--salida", required=True)
    orden = suborden.add_parser("lote")
    orden.add_argument("trabajos")
    orden.add_argument("--reanudar", action="store_true")
    orden = suborden.add_parser("segmentar")
    orden.add_argument("analisis")
    for opciones in suborden.choices.values():
        opciones._positionals.title = "Argumentos"
        opciones._optionals.title = "Opciones"
        ayuda = opciones._actions[0]
        opciones._remove_action(ayuda)
        opciones._optionals._group_actions.remove(ayuda)
        for bandera in ayuda.option_strings:
            opciones._option_string_actions.pop(bandera, None)
        opciones.add_argument("-h", "--ayuda", action="help", help="Mostrar la ayuda y salir")
    return analizador


def ejecutar_orden(opciones: argparse.Namespace) -> None:
    """Ejecuta una orden validada y escribe su resultado en la salida estándar."""
    if opciones.orden == "perfil":
        if Path(opciones.salida).exists():
            raise FileExistsError(opciones.salida)
        perfil = {
            "schema": 1,
            "film_format": opciones.formato,
            "film_identity": FORMATOS[opciones.formato],
            "physical": {
                "perforation_mm": None,
                "pitch_mm": None,
                "perforations_per_frame": None,
                "source": None,
            },
            "anchors": [
                {
                    "id": f"physical_{i + 1}",
                    "kind": "perforation",
                    "roi": [float(v) for v in zona.split(",")],
                }
                for i, zona in enumerate(opciones.zona)
            ],
            "settings": {
                **PREDETERMINADOS,
                "model": {
                    "traslacion": "translation",
                    "rigido-automatico": "rigid-auto",
                    "fisico-automatico": "physical-auto",
                }[opciones.modelo],
            },
        }
        perfil["capture"] = {
            "film_axis": "y",
            "pixels_per_mm": None,
            "dimension_tolerance_fraction": 0.15,
        }
        guardar_json_atomico(opciones.salida, validar_perfil(perfil))
        print(opciones.salida)
    elif opciones.orden == "inspeccionar":
        import numpy as np

        archivos = inventario(opciones.fuente)
        elegido = np.unique(
            np.linspace(0, len(archivos) - 1, min(opciones.muestras, len(archivos)), dtype=int)
        )
        print(
            json.dumps(
                {
                    "count": len(archivos),
                    "total_bytes": sum(f["size"] for f in archivos),
                    "first": archivos[0]["name"],
                    "last": archivos[-1]["name"],
                    "samples": [
                        {
                            "file": archivos[i]["name"],
                            "metadata": leer_analisis(Path(opciones.fuente) / archivos[i]["name"])[
                                1
                            ],
                        }
                        for i in elegido
                    ],
                },
                indent=2,
            )
        )
    elif opciones.orden == "calibrar":
        resultado = calibrar(
            opciones.referencia,
            json.loads(Path(opciones.perfil).read_text(encoding="utf-8-sig")),
            opciones.salida,
        )
        print(json.dumps({"anchors": len(resultado["anchors"]), "output": opciones.salida}))
    elif opciones.orden == "analizar":
        analizar(
            opciones.fuente,
            opciones.calibracion,
            opciones.salida,
            opciones.inicio,
            opciones.cantidad,
            opciones.paso,
            opciones.reanudar,
        )
    elif opciones.orden == "generar":
        print(
            json.dumps(
                representacion(
                    opciones.analisis,
                    opciones.salida,
                    ("preview" if opciones.formato == "previsualizacion" else opciones.formato),
                    opciones.limite,
                    opciones.correcciones,
                )
            )
        )
    elif opciones.orden == "informe":
        print(json.dumps(informe(opciones.analisis, opciones.salida)))
    elif opciones.orden == "corregir":
        print(
            json.dumps(
                guardar_correccion(
                    opciones.analisis,
                    opciones.salida,
                    opciones.fotograma,
                    [[1, 0, opciones.dx], [0, 1, opciones.dy], [0, 0, 1]],
                    opciones.motivo,
                )
            )
        )
    elif opciones.orden == "segmentar":
        from .segmentacion import segmentar_analisis

        print(json.dumps(segmentar_analisis(opciones.analisis)))
    else:
        trabajos = json.loads(Path(opciones.trabajos).read_text(encoding="utf-8"))["jobs"]
        for trabajo in trabajos:
            analizar(
                trabajo["source"],
                trabajo["calibration"],
                trabajo["output"],
                trabajo.get("start", 0),
                trabajo.get("count"),
                trabajo.get("step", 1),
                opciones.reanudar,
            )


def main() -> None:
    """Lee los argumentos de la terminal y ejecuta la orden solicitada."""
    ejecutar_orden(crear_analizador().parse_args())


if __name__ == "__main__":
    main()
