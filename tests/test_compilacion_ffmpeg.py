"""Integridad de la receta y los archivos multimedia antes de empaquetar."""

import json
import platform
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from herramientas import construir_ffmpeg as ffmpeg


class CompilacionFFmpegTests(unittest.TestCase):
    def test_rechaza_binarios_fuentes_y_version_alterados(self):
        with tempfile.TemporaryDirectory() as temporal:
            carpeta = Path(temporal)
            (carpeta / "bin").mkdir()
            (carpeta / "fuentes").mkdir()
            extension = ".exe" if sys.platform == "win32" else ""
            binarios = {}
            for nombre in ("ffmpeg", "ffprobe"):
                relativa = "bin/" + nombre + extension
                (carpeta / relativa).write_bytes(nombre.encode())
                binarios[relativa] = ffmpeg.sha256(carpeta / relativa)
            archivo = carpeta / "fuentes/original.tar"
            archivo.write_bytes(b"fuentes originales")
            fuentes = {"prueba": {"archivo": archivo.name, "sha256": ffmpeg.sha256(archivo)}}
            datos = dict(
                version=ffmpeg.VERSION,
                receta=ffmpeg.RECETA,
                sistema=sys.platform,
                arquitectura=platform.machine().lower(),
                fuentes=fuentes,
                binarios=binarios,
            )
            manifiesto = carpeta / "VERSION.json"
            manifiesto.write_text(json.dumps(datos), encoding="utf-8")
            with patch.object(ffmpeg, "FUENTES", fuentes):
                ffmpeg.verificar(carpeta)
                programa = carpeta / ("bin/ffmpeg" + extension)
                original = programa.read_bytes()
                programa.write_bytes(b"otra compilacion")
                with self.assertRaisesRegex(ValueError, "modificó ffmpeg"):
                    ffmpeg.verificar(carpeta)
                programa.write_bytes(original)
                archivo.write_bytes(b"otras fuentes")
                with self.assertRaisesRegex(ValueError, "fuentes incluidas"):
                    ffmpeg.verificar(carpeta)
                datos["version"] = "otra version"
                manifiesto.write_text(json.dumps(datos), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "receta fijada"):
                    ffmpeg.verificar(carpeta)
