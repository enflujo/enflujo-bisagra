"""Rutas temporales físicas e informes que sobreviven a un cierre abrupto."""

import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from herramientas.probar import ResultadoPruebas, preparar_temporales


class CorredorPruebasTests(unittest.TestCase):
    def test_informe_reintenta_un_reemplazo_bloqueado_sin_perder_el_estado(self):
        with tempfile.TemporaryDirectory() as temporal:
            ruta = Path(temporal) / "informe.json"
            ruta.write_text('{"anterior": true}', encoding="utf-8")
            resultado = ResultadoPruebas(io.StringIO(), True, 2, ruta_informe=ruta)
            resultado.testsRun = 7
            reemplazar = Path.replace
            intentos = []

            def reemplazo(archivo, destino):
                intentos.append(archivo)
                if len(intentos) == 1:
                    self.assertTrue(json.loads(ruta.read_text(encoding="utf-8"))["anterior"])
                    raise PermissionError("Lectura temporal en Windows")
                return reemplazar(archivo, destino)

            with patch.object(Path, "replace", reemplazo), patch("herramientas.probar.time.sleep"):
                resultado.guardar()
            self.assertEqual(len(intentos), 2)
            self.assertEqual(json.loads(ruta.read_text(encoding="utf-8"))["ejecutadas"], 7)

    def test_bloqueo_persistente_del_informe_sigue_siendo_error(self):
        with tempfile.TemporaryDirectory() as temporal:
            resultado = ResultadoPruebas(
                io.StringIO(), True, 2, ruta_informe=Path(temporal) / "informe.json"
            )
            with (
                patch.object(
                    Path, "replace", side_effect=PermissionError("Bloqueo persistente")
                ) as reemplazar,
                patch("herramientas.probar.time.sleep"),
            ):
                with self.assertRaises(PermissionError):
                    resultado.guardar()
            self.assertEqual(reemplazar.call_count, 20)

    def test_temporales_sin_alias_se_pueden_inventariar_y_reabrir(self):
        from bisagra_escritorio import almacenamiento, proyecto

        with tempfile.TemporaryDirectory() as temporal:
            raiz = Path(temporal)
            (raiz / "intermedio").mkdir()
            # Reproduce una base temporal que no coincide con su ruta física.
            with patch.object(tempfile, "tempdir", str(raiz / "intermedio/..")):
                preparar_temporales()
                with tempfile.TemporaryDirectory() as carpeta:
                    base = Path(carpeta)
                    self.assertEqual(base, base.resolve())
                    fuente = base / "fuente"
                    fuente.mkdir()
                    (fuente / "00001.png").write_bytes(b"original de prueba")
                    job = base / "trabajos/prueba"
                    (job / "analysis").mkdir(parents=True)
                    (job / "analysis/run.json").write_text(
                        json.dumps(
                            {"source_root": str(fuente), "calibration": {}, "selection": {}}
                        ),
                        encoding="utf-8",
                    )
                    ruta = base / "proyecto.bisagra"
                    proyecto.guardar(ruta, {"source": str(fuente)}, job)
                    self.assertEqual(proyecto.cargar(ruta)["job"], str(job))
                    filas, avisos = almacenamiento.inventario([job.parent], [ruta], job)
                    self.assertEqual(avisos, [])
                    self.assertEqual(len(filas), 1)
                    self.assertTrue(filas[0]["abierto"])

    def ejecutar(self, codigo, ruta):
        return subprocess.run(
            [sys.executable, "-B", "-c", codigo, str(ruta)],
            cwd=Path(__file__).resolve().parents[1],
            capture_output=True,
            text=True,
            timeout=20,
        )

    def test_fallo_se_informa_antes_de_un_cierre_abrupto(self):
        codigo = """
import os,sys,unittest
from functools import partial
from herramientas.probar import ResultadoPruebas
class Fallo(unittest.TestCase):
    def runTest(self):self.fail('fallo anterior al cierre')
class Cierre(unittest.TestCase):
    def runTest(self):os._exit(7)
suite=unittest.TestSuite([Fallo(),Cierre()])
unittest.TextTestRunner(verbosity=2,resultclass=partial(ResultadoPruebas,ruta_informe=sys.argv[1])).run(suite)
"""
        with tempfile.TemporaryDirectory() as temporal:
            ruta = Path(temporal) / "informe.json"
            resultado = self.ejecutar(codigo, ruta)
            self.assertEqual(resultado.returncode, 7)
            self.assertIn("fallo anterior al cierre", resultado.stderr)
            informe = json.loads(ruta.read_text(encoding="utf-8"))
            self.assertFalse(informe["terminadas"])
            self.assertFalse(informe["correctas"])
            self.assertEqual(informe["fallos"], 1)
            self.assertIn("Cierre", informe["en_curso"])
            self.assertIn("fallo anterior al cierre", informe["detalles"][0]["traza"])

    def test_informe_final_distingue_exito_y_omision(self):
        codigo = """
import sys,unittest
from functools import partial
from herramientas.probar import ResultadoPruebas
class Bien(unittest.TestCase):
    def runTest(self):pass
class Opcional(unittest.TestCase):
    def runTest(self):self.skipTest('herramienta opcional ausente')
suite=unittest.TestSuite([Bien(),Opcional()])
r=unittest.TextTestRunner(verbosity=2,resultclass=partial(ResultadoPruebas,ruta_informe=sys.argv[1])).run(suite)
raise SystemExit(not r.wasSuccessful())
"""
        with tempfile.TemporaryDirectory() as temporal:
            ruta = Path(temporal) / "informe.json"
            resultado = self.ejecutar(codigo, ruta)
            self.assertEqual(resultado.returncode, 0, resultado.stderr)
            informe = json.loads(ruta.read_text(encoding="utf-8"))
            self.assertTrue(informe["terminadas"])
            self.assertTrue(informe["correctas"])
            self.assertEqual(informe["ejecutadas"], 2)
            self.assertEqual(informe["omitidas"], 1)
            self.assertIsNone(informe["en_curso"])

    def test_subprueba_fallida_se_conserva_antes_de_un_cierre(self):
        codigo = """
import os,sys,unittest
from functools import partial
from herramientas.probar import ResultadoPruebas
class Subprueba(unittest.TestCase):
    def runTest(self):
        with self.subTest(caso='fallo'):self.fail('fallo de subprueba')
        os._exit(7)
unittest.TextTestRunner(verbosity=2,resultclass=partial(ResultadoPruebas,ruta_informe=sys.argv[1])).run(unittest.TestSuite([Subprueba()]))
"""
        with tempfile.TemporaryDirectory() as temporal:
            ruta = Path(temporal) / "informe.json"
            resultado = self.ejecutar(codigo, ruta)
            self.assertEqual(resultado.returncode, 7)
            self.assertIn("fallo de subprueba", resultado.stderr)
            informe = json.loads(ruta.read_text(encoding="utf-8"))
            self.assertFalse(informe["terminadas"])
            self.assertEqual(informe["fallos"], 1)
            self.assertIn("caso='fallo'", informe["detalles"][0]["prueba"])


if __name__ == "__main__":
    unittest.main()
