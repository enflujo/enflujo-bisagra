"""Portabilidad comprobable sin ejecutar otro sistema operativo."""

import json
import struct
import tempfile
import unittest
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from bisagra.concurrencia import mapear_acotado
from bisagra_escritorio.diagnostico import guardar
from herramientas.auditar_binarios import auditar, versiones_macho
from herramientas.verificar_entorno import comprobar_opencv_macos, comprobar_plugins_linux


def macho(minimo, arquitectura=0x01000007):
    return struct.pack("<IiiIIIII", 0xFEEDFACF, arquitectura, 3, 6, 1, 24, 0, 0) + struct.pack(
        "<IIIIII", 0x32, 24, 1, minimo, 0x000F0000, 0
    )


class CompatibilidadTests(unittest.TestCase):
    def test_opencv_rechaza_libaom_de_macos_14_antes_del_empaquetado(self):
        with tempfile.TemporaryDirectory() as temporal:
            raiz = Path(temporal)
            paquete = raiz / "cv2"
            bibliotecas = paquete / ".dylibs"
            bibliotecas.mkdir(parents=True)
            (paquete / "cv2.abi3.so").write_bytes(macho(0x000C0000))
            biblioteca = bibliotecas / "libaom.3.dylib"
            biblioteca.write_bytes(macho(0x000E0000))
            informe = raiz / "informes/opencv.json"
            with patch("herramientas.auditar_binarios.platform.machine", return_value="x86_64"):
                with self.assertRaisesRegex(ValueError, "libaom.3.dylib"):
                    comprobar_opencv_macos(paquete, informe)
                self.assertFalse(informe.exists())
                biblioteca.write_bytes(macho(0x000C0000))
                comprobar_opencv_macos(paquete, informe)
            resultado = json.loads(informe.read_text(encoding="utf-8"))
            self.assertEqual(len(resultado["binarios"]), 2)
            self.assertEqual(resultado["arquitectura"], "x86_64")

    def test_detecta_dependencia_de_x11_ausente_antes_de_abrir_la_interfaz(self):
        with tempfile.TemporaryDirectory() as temporal:
            carpeta = Path(temporal)
            (carpeta / "platforms").mkdir()
            (carpeta / "platforms/libqxcb.so").write_bytes(b"plugin de prueba")
            with patch(
                "herramientas.verificar_entorno.subprocess.check_output",
                return_value="libxcb-shape.so.0 => not found\nlibc.so.6 => /lib/libc.so.6\n",
            ):
                with self.assertRaisesRegex(RuntimeError, "libxcb-shape.so.0"):
                    comprobar_plugins_linux(carpeta)

    def test_linux_rechaza_otra_arquitectura_y_glibc_mas_nueva(self):
        with tempfile.TemporaryDirectory() as temporal:
            raiz = Path(temporal)
            cabecera = bytearray(20)
            cabecera[:6] = b"\x7fELF\x02\x01"
            struct.pack_into("<H", cabecera, 18, 183)
            (raiz / "lib.so").write_bytes(cabecera)
            with patch(
                "herramientas.auditar_binarios.subprocess.check_output", return_value="GLIBC_2.39"
            ):
                auditar(raiz, "linux", "arm64")
                with self.assertRaisesRegex(ValueError, "otra arquitectura"):
                    auditar(raiz, "linux", "x86_64")
            with patch(
                "herramientas.auditar_binarios.subprocess.check_output", return_value="GLIBC_2.40"
            ):
                with self.assertRaisesRegex(ValueError, "superior"):
                    auditar(raiz, "linux", "arm64")

    def test_macos_rechaza_biblioteca_moderna_aunque_el_bundle_diga_monterey(self):
        with tempfile.TemporaryDirectory() as temporal:
            raiz = Path(temporal)
            (raiz / "Python").write_bytes(macho(0x000C0000))
            self.assertEqual(len(auditar(raiz, "darwin", "x86_64")["binarios"]), 1)
            (raiz / "QtCore").write_bytes(macho(0x000E0400))
            with self.assertRaisesRegex(ValueError, "mínimo macOS incompatible"):
                auditar(raiz, "darwin", "x86_64")

    def test_universal_revisa_la_arquitectura_que_se_distribuye(self):
        intel, arm = macho(0x000C0000), macho(0x000E0000, 0x0100000C)
        inicio = 8 + 2 * 20
        datos = struct.pack(">II", 0xCAFEBABE, 2)
        datos += struct.pack(">iiIII", 0x01000007, 3, inicio, len(intel), 0)
        datos += struct.pack(">iiIII", 0x0100000C, 0, inicio + len(intel), len(arm), 0)
        datos += intel + arm
        self.assertEqual([p["minimo"] for p in versiones_macho(datos)], [(12, 0, 0), (14, 0, 0)])
        with tempfile.TemporaryDirectory() as temporal:
            raiz = Path(temporal)
            (raiz / "Qt").write_bytes(datos)
            auditar(raiz, "darwin", "x86_64")
            with self.assertRaises(ValueError):
                auditar(raiz, "darwin", "arm64")

    def test_concurrencia_conserva_orden_y_no_consume_la_bobina_por_adelantado(self):
        leidas = []

        def entradas():
            for i in range(100):
                leidas.append(i)
                yield i

        with ThreadPoolExecutor(max_workers=2) as grupo:
            resultados = mapear_acotado(grupo, lambda i: i * i, entradas(), 3)
            self.assertEqual(next(resultados), 0)
            self.assertEqual(len(leidas), 3)
            self.assertEqual(next(resultados), 1)
            self.assertEqual(len(leidas), 4)
            resultados.close()
            self.assertEqual(len(leidas), 4)

    def test_fallo_cancela_tareas_pendientes(self):
        class Grupo:
            def __init__(self):
                self.tareas = []

            def submit(self, funcion, valor):
                tarea = Future()
                if not self.tareas:
                    tarea.set_exception(ValueError("fotograma inválido"))
                self.tareas.append(tarea)
                return tarea

        grupo = Grupo()
        with self.assertRaisesRegex(ValueError, "fotograma inválido"):
            list(mapear_acotado(grupo, None, range(20), 3))
        self.assertEqual(len(grupo.tareas), 3)
        self.assertTrue(all(t.cancelled() for t in grupo.tareas[1:]))

    def test_diagnostico_se_puede_compartir_sin_rutas_del_usuario(self):
        with tempfile.TemporaryDirectory() as temporal:
            ruta = Path(temporal) / "diagnostico.json"
            guardar(ruta)
            informe = json.loads(ruta.read_text(encoding="utf-8"))
            self.assertIn("arquitectura", informe)
            self.assertIn("qt", informe["bibliotecas"])
            self.assertNotIn(str(Path.home()), ruta.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
