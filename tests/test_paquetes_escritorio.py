"""Liberación de volúmenes de distribución cuando falla una comprobación."""

import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from herramientas import verificar_portable


class PaquetesEscritorioTests(unittest.TestCase):
    def test_dmg_se_desmonta_si_falla_la_aplicacion_copiada(self):
        raiz = Path(__file__).resolve().parents[1]
        with (
            tempfile.TemporaryDirectory() as temporal,
            patch.object(verificar_portable.sys, "platform", "darwin"),
            patch.object(verificar_portable.platform, "machine", return_value="arm64"),
            patch.object(verificar_portable.subprocess, "run") as ejecutar,
        ):
            carpeta = Path(temporal)
            with self.assertRaisesRegex(RuntimeError, "apertura fallida"):
                with verificar_portable.ejecutable_distribuido(raiz, carpeta) as ejecutable:
                    self.assertEqual(ejecutable, carpeta / "bisagra.app/Contents/MacOS/bisagra")
                    raise RuntimeError("apertura fallida")
            comandos = [c.args[0] for c in ejecutar.call_args_list]
            self.assertIn("-readonly", comandos[1])
            self.assertEqual(comandos[-1], ["hdiutil", "detach", str(carpeta / "volumen")])

    def test_dmg_se_desmonta_si_no_se_puede_copiar(self):
        raiz = Path(__file__).resolve().parents[1]

        def ejecutar(comando, **opciones):
            if comando[0] == "ditto":
                raise subprocess.CalledProcessError(1, comando)

        with (
            tempfile.TemporaryDirectory() as temporal,
            patch.object(verificar_portable.sys, "platform", "darwin"),
            patch.object(verificar_portable.platform, "machine", return_value="x86_64"),
            patch.object(verificar_portable.subprocess, "run", side_effect=ejecutar) as proceso,
        ):
            with self.assertRaises(subprocess.CalledProcessError):
                with verificar_portable.ejecutable_distribuido(raiz, Path(temporal)):
                    self.fail("No debe ejecutar una copia incompleta")
            self.assertEqual(proceso.call_args.args[0][:2], ["hdiutil", "detach"])

    def test_no_intenta_desmontar_una_imagen_que_no_se_monto(self):
        raiz = Path(__file__).resolve().parents[1]

        def ejecutar(comando, **opciones):
            if comando[:2] == ["hdiutil", "attach"]:
                raise subprocess.CalledProcessError(1, comando)

        with (
            tempfile.TemporaryDirectory() as temporal,
            patch.object(verificar_portable.sys, "platform", "darwin"),
            patch.object(verificar_portable.platform, "machine", return_value="arm64"),
            patch.object(verificar_portable.subprocess, "run", side_effect=ejecutar) as proceso,
        ):
            with self.assertRaises(subprocess.CalledProcessError):
                with verificar_portable.ejecutable_distribuido(raiz, Path(temporal)):
                    self.fail("No debe ejecutar una imagen que no se pudo montar")
            self.assertEqual(proceso.call_count, 2)


if __name__ == "__main__":
    unittest.main()
