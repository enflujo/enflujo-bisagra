"""Identidad única del paquete, los proyectos y las preferencias de bisagra."""

import importlib.util
import json
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

import bisagra
from bisagra_escritorio import proyecto
from bisagra_escritorio.instalacion_fusion import NOMBRE


class IdentidadBisagraTests(unittest.TestCase):
    def test_paquetes_comandos_version_y_recursos_sin_aliases(self):
        raiz = Path(__file__).resolve().parents[1]
        datos = tomllib.loads((raiz / "pyproject.toml").read_text(encoding="utf-8"))
        self.assertEqual(datos["project"]["name"], "bisagra")
        self.assertEqual(datos["project"]["version"], bisagra.__version__)
        self.assertEqual(datos["project"]["scripts"], {"bisagra": "bisagra.__main__:main"})
        self.assertEqual(
            datos["project"]["gui-scripts"],
            {"bisagra-escritorio": "bisagra_escritorio.aplicacion:main"},
        )
        # El corredor aísla preferencias; un proceso nuevo comprueba el espacio
        # de nombres real sin escribir ninguna preferencia del usuario.
        nombre = subprocess.check_output(
            [
                sys.executable,
                "-B",
                "-c",
                "from bisagra_escritorio.preferencias import ajustes; print(ajustes().applicationName())",
            ],
            text=True,
        ).strip()
        self.assertEqual(nombre, "bisagra")
        self.assertEqual(NOMBRE, "bisagra Importar.lua")
        self.assertTrue((raiz / "Abrir bisagra.vbs").is_file())
        self.assertFalse((raiz / "bisagra_escritorio/recursos/migracion_firma.json").exists())
        for anterior in ("estabilizador", "estabilizador_escritorio", "filmsteady"):
            self.assertIsNone(importlib.util.find_spec(anterior))

    def test_proyecto_bisagra_sin_campos_de_compatibilidad(self):
        with tempfile.TemporaryDirectory() as temporal:
            ruta = Path(temporal) / "ejemplo.bisagra"
            proyecto.guardar(ruta, {"source": ""})
            datos = json.loads(ruta.read_text(encoding="utf-8"))
            self.assertEqual(set(datos), {"aplicacion", "version", "configuracion", "trabajo"})
            self.assertEqual(datos["aplicacion"], "bisagra")
            self.assertIsNone(proyecto.cargar(ruta)["job"])
            datos = {
                "application": "Bisagra",
                "schema": 1,
                "configuration": {"source": ""},
                "job": None,
            }
            ruta.write_text(json.dumps(datos), encoding="utf-8")
            with self.assertRaises(ValueError):
                proyecto.cargar(ruta)

    def test_se_rechazan_extensiones_e_identidades_anteriores(self):
        with tempfile.TemporaryDirectory() as temporal:
            raiz = Path(temporal)
            for nombre in ("estabilizador", "Filmsteady"):
                ruta = raiz / "anterior.bisagra"
                ruta.write_text(
                    json.dumps(
                        {
                            "aplicacion": nombre,
                            "version": 1,
                            "configuracion": {"source": ""},
                            "trabajo": None,
                        }
                    ),
                    encoding="utf-8",
                )
                with self.assertRaises(ValueError):
                    proyecto.cargar(ruta)
            for extension in (".estabilizador", ".filmsteady", ".json"):
                ruta = raiz / ("anterior" + extension)
                with self.assertRaises(ValueError):
                    proyecto.guardar(ruta, {"source": ""})
                ruta.write_text(
                    json.dumps(
                        {
                            "aplicacion": "bisagra",
                            "version": 1,
                            "configuracion": {"source": ""},
                            "trabajo": None,
                        }
                    ),
                    encoding="utf-8",
                )
                with self.assertRaises(ValueError):
                    proyecto.cargar(ruta)
