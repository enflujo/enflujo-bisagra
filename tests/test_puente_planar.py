"""Conversión geométrica y serialización experimental de matrices para PlanarTransform."""

import json
import subprocess
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np
import test_secuencia_completa as fixtures

from bisagra.entrada_salida import guardar_json_atomico, huella_datos, inventario
from bisagra_escritorio.puente_planar import (
    base_normalizada,
    escribir_completo,
    escribir_prueba,
    matriz_planar,
)


class PlanarGeometryTests(unittest.TestCase):
    def test_corners_and_pixel_centers_with_translation_rotation_and_inverse(self):
        dimensiones = (3040, 4056)
        h, w = dimensiones
        m = np.eye(3)
        m[:2] = cv2.getRotationMatrix2D(((w - 1) / 2, (h - 1) / 2), 1.5, 1)
        m[:2, 2] += [13, -9]
        n = base_normalizada(dimensiones)
        native = np.array(matriz_planar(m, dimensiones))
        inversa = np.array(matriz_planar(m, dimensiones, True))
        np.testing.assert_allclose(n @ [(w - 1) / 2, (h - 1) / 2, 1], [0.5, 0.5, 1])
        for x, y in [(0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1), (123.25, 101.75)]:
            p = n @ [x, y, 1]
            actual = np.array([p[0], p[1], 0, 1]) @ native
            wanted = n @ m @ [x, y, 1]
            np.testing.assert_allclose(actual[:2] / actual[3], wanted[:2] / wanted[2], atol=1e-12)
            restored = actual @ inversa
            np.testing.assert_allclose(restored[:2] / restored[3], p[:2], atol=1e-12)

    def test_scale_is_not_silently_introduced(self):
        with self.assertRaises(ValueError):
            matriz_planar(np.diag([1.1, 1, 1]), (100, 200))


class PlanarProbeTests(unittest.TestCase):
    def fixture(self, raiz):
        trabajo, filas = fixtures.FullSequenceTests().fixture(raiz)
        especificacion = json.loads((trabajo / "run.json").read_text())
        especificacion["source_inventory_digest"] = huella_datos(
            inventario(especificacion["source_root"])
        )
        especificacion["execution"] = {"reference_index": 1}
        guardar_json_atomico(trabajo / "run.json", especificacion)
        return trabajo, filas

    def test_small_probe_rejects_missing_estimates_and_requires_reference(self):
        with tempfile.TemporaryDirectory() as d:
            raiz = Path(d)
            trabajo, filas = self.fixture(raiz)
            with self.assertRaises(ValueError):
                escribir_prueba(trabajo, raiz / "bad", 0, 129)
            filas[1].update(status="review", matrix_source_to_reference_original=None)
            guardar_json_atomico(trabajo / "batch_000000.json", filas)
            with self.assertRaisesRegex(ValueError, "correcciones válidas"):
                escribir_prueba(trabajo, raiz / "bad", 0, 3)

    @unittest.skipUnless(
        Path(r"C:\Program Files\Blackmagic Design\DaVinci Resolve\fuscript.exe").exists(),
        "Blackmagic interpreter required",
    )
    def test_native_settings_parser_roundtrip_without_connecting_to_resolve(self):
        with tempfile.TemporaryDirectory() as d:
            raiz = Path(d)
            trabajo, _ = self.fixture(raiz)
            resultado = escribir_prueba(trabajo, raiz / "probe", 0, 3)
            codigo = """local f=assert(io.open(arg[1],"w"))
local ok,e=pcall(function()
local t=assert(bmd.readfile(arg[2]));local s=bmd.writestring(t)
assert(s:find("Dimension.PlanarTransform") and s:find("Matrix") and s:find("ToRef"))
local q=assert(bmd.readstring(s));local n=0
for _,v in pairs(q.Tools) do if type(v)=="table" then n=n+1 end end
assert(n==8);f:write("NATIVE_PARSE_OK")
end)
if not ok then f:write(tostring(e)) end;f:close()"""
            archivo_lua = raiz / "parse.lua"
            archivo_lua.write_text(codigo)
            informe = raiz / "parse.log"
            subprocess.run(
                [
                    r"C:\Program Files\Blackmagic Design\DaVinci Resolve\fuscript.exe",
                    str(archivo_lua),
                    str(informe),
                    resultado["settings"],
                ],
                capture_output=True,
                timeout=10,
            )
            self.assertEqual(informe.read_text(), "NATIVE_PARSE_OK")
            self.assertFalse(
                json.loads((raiz / "probe" / "probe.json").read_text())["native_render_verified"]
            )

    @unittest.skipUnless(
        Path(r"C:\Program Files\Blackmagic Design\DaVinci Resolve\fuscript.exe").exists(),
        "Blackmagic interpreter required",
    )
    def test_full_native_matrix_import_model_resume_integrity_and_undo(self):
        with tempfile.TemporaryDirectory() as d:
            raiz = Path(d)
            trabajo, filas = fixtures.FullSequenceTests().fixture(raiz, 600)
            especificacion = json.loads((trabajo / "run.json").read_text())
            especificacion["source_inventory_digest"] = huella_datos(
                inventario(especificacion["source_root"])
            )
            especificacion["execution"] = {"reference_index": 100}
            guardar_json_atomico(trabajo / "run.json", especificacion)
            resultado = escribir_completo(trabajo, raiz / "full")
            metadatos = json.loads(Path(resultado["manifest"]).read_text())
            harness = Path(__file__).with_name("simulacion_planar_completa.lua").read_text()
            for clave, valor in {
                "FOLDER": json.dumps(resultado["folder"]),
                "NODE": json.dumps(metadatos["node"]),
                "TRACK": json.dumps(metadatos["track"]),
                "TOTAL": "600",
                "SOURCE": json.dumps(especificacion["source_root"].replace("\\", "/").lower()),
            }.items():
                harness = harness.replace("@@" + clave + "@@", valor)
            archivo_lua = raiz / "test.lua"
            informe = raiz / "test.log"
            for fallback in ("true", "false"):
                archivo_lua.write_text(
                    harness.replace("@@SAVED_FALLBACK@@", fallback), encoding="utf-8"
                )
                subprocess.run(
                    [
                        r"C:\Program Files\Blackmagic Design\DaVinci Resolve\fuscript.exe",
                        str(archivo_lua),
                        str(informe),
                    ],
                    capture_output=True,
                    timeout=15,
                )
                self.assertEqual(informe.read_text(), "PLANAR_FULL_OK 600\n", informe.read_text())
                # Next run creates another independent model; the package is immutable.
            self.assertLess(Path(resultado["script"]).stat().st_size, 20000)


if __name__ == "__main__":
    unittest.main()
