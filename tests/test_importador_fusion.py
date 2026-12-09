"""Execute exported Lua in the installed interpreter against a fake host.

This checks real Lua syntax, bounded API requests and resume semantics, not
Resolve's native curve implementation or its performance.
"""

import json
import subprocess
import tempfile
import unittest
from pathlib import Path

import test_secuencia_completa as fixtures

from bisagra.entrada_salida import guardar_json_atomico
from bisagra_escritorio.puente_resolve import escribir_completo, escribir_optimizacion_angulo

FUSCRIPT = Path(r"C:\Program Files\Blackmagic Design\DaVinci Resolve\fuscript.exe")


@unittest.skipUnless(FUSCRIPT.exists(), "Installed Lua interpreter required")
class FusionImporterTests(unittest.TestCase):
    def test_constant_angle_removed_but_variable_angle_preserved(self):
        with tempfile.TemporaryDirectory() as d:
            raiz = Path(d)
            trabajo, filas = fixtures.FullSequenceTests().fixture(raiz, 4)
            aplanado = escribir_completo(trabajo, raiz / "flat.lua")
            metadatos = json.loads(Path(aplanado["manifest"]).read_text())
            self.assertEqual(metadatos["importer"]["constant_angle"], 0)
            self.assertEqual(metadatos["importer"]["keyframes"], 8)
            self.assertTrue(Path(aplanado["data"]).exists())
            self.assertEqual(metadatos["importer"]["data"]["frames"], 4)
            filas[2]["matrix_source_to_reference_original"] = [[0, -1, 4055], [1, 0, 0], [0, 0, 1]]
            guardar_json_atomico(trabajo / "batch_000000.json", filas)
            varied = escribir_completo(trabajo, raiz / "varied.lua")
            metadatos = json.loads(Path(varied["manifest"]).read_text())
            self.assertIsNone(metadatos["importer"]["constant_angle"])
            self.assertEqual(metadatos["importer"]["keyframes"], 12)
            with self.assertRaisesRegex(ValueError, "giro varía"):
                escribir_optimizacion_angulo(varied["manifest"], raiz / "reject.lua")

    def test_existing_node_optimization_and_failure_restore(self):
        with tempfile.TemporaryDirectory() as d:
            raiz = Path(d)
            metadatos = raiz / "source.json"
            guardar_json_atomico(
                metadatos,
                {
                    "source_root": str(raiz / "source"),
                    "importer": {"id": "a" * 64},
                    "samples": [{"fusion_frame": i, "angle": 0} for i in range(20, 24)],
                },
            )
            resultado = escribir_optimizacion_angulo(metadatos, raiz / "optimize.lua")
            harness = (
                Path(__file__)
                .with_name("simulacion_optimizacion_fusion.lua")
                .read_text()
                .replace("@@SCRIPT@@", json.dumps(resultado["script"]))
            )
            (raiz / "test.lua").write_text(harness, encoding="utf-8")
            informe = raiz / "test.log"
            subprocess.run(
                [str(FUSCRIPT), str(raiz / "test.lua"), str(informe)],
                capture_output=True,
                timeout=15,
            )
            self.assertIn("OPTIMIZE_OK", informe.read_text(), informe.read_text())

    def test_native_lua_bounded_merge_resume_and_error_cleanup(self):
        with tempfile.TemporaryDirectory() as d:
            raiz = Path(d)
            trabajo, filas = fixtures.FullSequenceTests().fixture(raiz, 600)
            resultado = escribir_completo(trabajo, raiz / "import.lua")
            archivo_lua = Path(resultado["script"]).read_text(encoding="utf-8")
            self.assertNotIn("GetKeyFrames()", archivo_lua)
            self.assertNotIn("c.CurrentTime=", archivo_lua)
            prueba = (
                Path(__file__)
                .with_name("simulacion_importacion_fusion.lua")
                .read_text(encoding="utf-8")
            )
            prueba = (
                prueba.replace("@@SCRIPT@@", json.dumps(resultado["script"]))
                .replace("@@SOURCE@@", json.dumps(str(raiz / "source").replace("\\", "/").lower()))
                .replace("@@TOTAL@@", "600")
            )
            harness = raiz / "harness.lua"
            harness.write_text(prueba, encoding="utf-8")
            informe = raiz / "harness.log"
            p = subprocess.run(
                [str(FUSCRIPT), str(harness), str(informe)],
                capture_output=True,
                text=True,
                timeout=15,
            )
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            registro = Path(str(resultado["script"]) + ".import.log")
            evidence = informe.read_text() if informe.exists() else "No harness report"
            self.assertIn("READBACK_FAILURE_RETRY_OK", evidence)
            self.assertIn(
                "BOUNDED_RESUME_OK 600",
                evidence,
                (
                    evidence
                    + "\n"
                    + (registro.read_text() if registro.exists() else "No importer log")
                )[-4000:],
            )


if __name__ == "__main__":
    unittest.main()
