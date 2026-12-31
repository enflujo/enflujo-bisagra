"""Aislamiento del compilador y verificación de fuentes de LibRaw para Monterey."""

import hashlib
import io
import os
import shutil
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from herramientas.construir_rawpy_macos import construir, entorno_compilacion, extraer


class CompilacionRawpyMacTests(unittest.TestCase):
    def test_fuentes_alteradas_no_se_extraen(self):
        with tempfile.TemporaryDirectory() as temporal:
            raiz = Path(temporal)
            archivo = raiz / "fuentes.tar.gz"
            archivo.write_bytes(b"descarga alterada")
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                extraer(archivo, raiz / "destino", "0" * 64)
            self.assertFalse((raiz / "destino").exists())

    def test_un_archivo_verificado_no_puede_escribir_fuera_del_destino(self):
        with tempfile.TemporaryDirectory() as temporal:
            raiz = Path(temporal)
            archivo = raiz / "fuentes.tar.gz"
            with tarfile.open(archivo, "w:gz") as tar:
                entrada = tarfile.TarInfo("../fuera.txt")
                entrada.size = 3
                tar.addfile(entrada, io.BytesIO(b"mal"))
            huella = hashlib.sha256(archivo.read_bytes()).hexdigest()
            with self.assertRaises(tarfile.FilterError):
                extraer(archivo, raiz / "destino", huella)
            self.assertFalse((raiz / "fuera.txt").exists())

    def test_fuentes_verificadas_conservan_el_contenido(self):
        with tempfile.TemporaryDirectory() as temporal:
            raiz = Path(temporal)
            archivo = raiz / "fuentes.tar.gz"
            with tarfile.open(archivo, "w:gz") as tar:
                entrada = tarfile.TarInfo("jpeg/README")
                entrada.size = 6
                tar.addfile(entrada, io.BytesIO(b"avisos"))
            huella = hashlib.sha256(archivo.read_bytes()).hexdigest()
            destino = extraer(archivo, raiz / "destino", huella)
            self.assertEqual((destino / "README").read_bytes(), b"avisos")

    @unittest.skipUnless(shutil.which("cmake"), "Requiere CMake para evaluar el toolchain")
    def test_cmake_aplica_el_toolchain_y_no_hereda_la_busqueda_de_homebrew(self):
        with tempfile.TemporaryDirectory() as temporal:
            raiz = Path(temporal)
            with patch.dict(
                os.environ, {"CMAKE_PREFIX_PATH": "/usr/local", "RAWPY_USE_SYSTEM_LIBRAW": "1"}
            ):
                entorno = entorno_compilacion(raiz)
                self.assertEqual(os.environ["CMAKE_PREFIX_PATH"], "/usr/local")
                self.assertEqual(entorno["RAWPY_USE_SYSTEM_LIBRAW"], "0")
            prueba = raiz / "probar.cmake"
            prueba.write_text(
                'include("$ENV{CMAKE_TOOLCHAIN_FILE}")\n'
                'if(NOT CMAKE_OSX_DEPLOYMENT_TARGET STREQUAL "12.0" OR '
                'NOT CMAKE_OSX_ARCHITECTURES STREQUAL "x86_64")\n'
                'message(FATAL_ERROR "Destino incorrecto")\nendif()\n'
                'if(NOT CMAKE_IGNORE_PREFIX_PATH STREQUAL "/usr/local;/opt/homebrew")\n'
                'message(FATAL_ERROR "Homebrew sigue habilitado")\nendif()\n'
                'if(NOT JPEG_LIBRARY STREQUAL "${CMAKE_PREFIX_PATH}/lib/libjpeg.a")\n'
                'message(FATAL_ERROR "JPEG no pertenece al prefijo aislado")\nendif()\n',
                encoding="utf-8",
            )
            subprocess.run(["cmake", "-P", str(prueba)], env=entorno, check=True)

    def test_no_compila_ni_descarga_en_otra_plataforma(self):
        with patch("herramientas.construir_rawpy_macos.sys.platform", "win32"):
            with self.assertRaisesRegex(RuntimeError, "macOS Intel"):
                construir("no-debe-crearse")
