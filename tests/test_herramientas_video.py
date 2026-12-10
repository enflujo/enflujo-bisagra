"""Configuración local de FFmpeg sin instalar ni modificar Windows."""

import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QSettings

from bisagra_escritorio import herramientas_video as video
from bisagra_escritorio import preferencias


class HerramientasVideoTests(unittest.TestCase):
    def setUp(self):
        self.temporal = tempfile.TemporaryDirectory()
        self.raiz = Path(self.temporal.name)
        self.ajustes = QSettings(str(self.raiz / "configuracion.ini"), QSettings.IniFormat)
        self.parche = patch.object(preferencias, "ajustes", return_value=self.ajustes)
        self.parche.start()
        self.ruta_anterior = os.environ.get("PATH", "")

    def tearDown(self):
        os.environ["PATH"] = self.ruta_anterior
        self.parche.stop()
        self.temporal.cleanup()

    def pareja(self):
        carpeta = self.raiz / "herramientas" / "bin"
        carpeta.mkdir(parents=True)
        for nombre in ("ffmpeg", "ffprobe"):
            (carpeta / (nombre + (".exe" if os.name == "nt" else ""))).write_bytes(b"prueba")
        return carpeta

    def test_valida_ambos_programas_y_recuerda_la_carpeta(self):
        carpeta = self.pareja()

        def ejecutar(args, **opciones):
            self.assertEqual(args[1:], ["-version"])
            self.assertEqual(opciones["timeout"], 8)
            return SimpleNamespace(
                returncode=0, stdout=(Path(args[0]).stem + " version prueba").encode()
            )

        with patch.object(video.subprocess, "run", side_effect=ejecutar) as ejecutar:
            self.assertEqual(video.guardar(carpeta.parent), carpeta.resolve())
            self.assertEqual(ejecutar.call_count, 2)
        self.assertEqual(self.ajustes.value("carpeta_ffmpeg"), str(carpeta.resolve()))
        os.environ["PATH"] = self.ruta_anterior
        video.restaurar()
        self.assertEqual(os.environ["PATH"].split(os.pathsep)[0], str(carpeta.resolve()))

    def test_no_cambia_preferencias_si_falta_un_programa_o_falla(self):
        carpeta = self.pareja()
        with patch.object(
            video.subprocess, "run", return_value=SimpleNamespace(returncode=1, stdout=b"")
        ):
            with self.assertRaises(ValueError):
                video.guardar(carpeta)
        self.assertIsNone(self.ajustes.value("carpeta_ffmpeg"))
        self.assertEqual(os.environ["PATH"], self.ruta_anterior)
        (carpeta / ("ffprobe.exe" if os.name == "nt" else "ffprobe")).unlink()
        with self.assertRaises(ValueError):
            video.guardar(carpeta)

    def test_carpeta_recordada_que_ya_no_existe_no_impide_abrir(self):
        self.ajustes.setValue("carpeta_ffmpeg", str(self.raiz / "eliminada"))
        video.restaurar()
        self.assertEqual(os.environ["PATH"], video._ruta_original)

    def test_paquete_usa_su_copia_aunque_haya_preferencias_y_otro_path(self):
        carpeta = self.pareja()
        distribuida = self.raiz / "paquete movido" / "video" / "bin"
        distribuida.parent.mkdir(parents=True)
        carpeta.rename(distribuida)
        self.ajustes.setValue("carpeta_ffmpeg", "otra version recordada")
        with (
            patch.object(video.sys, "frozen", True, create=True),
            patch.object(video.sys, "_MEIPASS", str(distribuida.parents[1]), create=True),
            patch.object(video.shutil, "which", return_value="otra version en PATH") as buscar,
        ):
            video.restaurar()
            for nombre in ("ffmpeg", "ffprobe"):
                self.assertEqual(Path(video.ejecutable(nombre)).parent, distribuida.resolve())
            self.assertTrue(video.disponibles())
            buscar.assert_not_called()
            with self.assertRaisesRegex(ValueError, "incluida"):
                video.guardar(carpeta)
        self.assertEqual(self.ajustes.value("carpeta_ffmpeg"), "otra version recordada")

    def test_paquete_incompleto_no_cambia_silenciosamente_a_version_del_sistema(self):
        with (
            patch.object(video.sys, "frozen", True, create=True),
            patch.object(video.sys, "_MEIPASS", str(self.raiz), create=True),
            patch.object(video.shutil, "which", return_value="ffmpeg del sistema") as buscar,
        ):
            with self.assertRaisesRegex(ValueError, "paquete completo"):
                video.ejecutable("ffmpeg")
            buscar.assert_not_called()
