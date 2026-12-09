"""Installation lifecycle, portable launcher and the guided export flow."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import test_secuencia_completa as fixtures
from PySide6.QtCore import QPoint, QSettings, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog

from bisagra_escritorio import instalacion_fusion as instalacion
from bisagra_escritorio.interfaz import aplicar_estilo
from bisagra_escritorio.panel_exportar_datos import PanelExportarDatos, escribir_lanzador


class InstalacionFusionTests(unittest.TestCase):
    def test_paths_for_three_systems_and_detection_prefers_installed_importer(self):
        home = Path("/users/alguien")
        for sistema, env, esperada in [
            (
                "win32",
                {"APPDATA": "/roaming", "PROGRAMDATA": "/shared"},
                Path("/roaming/Blackmagic Design/DaVinci Resolve/Support/Fusion/Scripts/Comp"),
            ),
            (
                "darwin",
                {},
                home
                / "Library/Application Support/Blackmagic Design/DaVinci Resolve/Fusion/Scripts/Comp",
            ),
            ("linux", {}, home / ".local/share/DaVinciResolve/Fusion/Scripts/Comp"),
        ]:
            self.assertEqual(
                instalacion.carpetas_scripts(sistema=sistema, home=home, entorno=env)[0], esperada
            )
        with tempfile.TemporaryDirectory() as d:
            primera = Path(d) / "a/Scripts/Comp"
            segunda = Path(d) / "b/Scripts/Comp"
            primera.mkdir(parents=True)
            segunda.mkdir(parents=True)
            (segunda / instalacion.NOMBRE).write_text("-- bisagra: old", encoding="utf-8")
            self.assertEqual(instalacion.detectar_carpeta([primera, segunda]), segunda)

    def test_install_current_update_and_foreign_file_backup(self):
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d) / "Scripts/Comp"
            self.assertEqual(instalacion.estado_importador(folder), "ausente")
            ruta, copia = instalacion.instalar_importador(folder)
            self.assertIsNone(copia)
            self.assertEqual(instalacion.estado_importador(folder), "actual")
            self.assertIsNone(instalacion.instalar_importador(folder)[1])
            for anterior, estado in [
                ("-- bisagra: old\n", "anterior"),
                ("-- personal\n", "distinto"),
            ]:
                ruta.write_text(anterior, encoding="utf-8")
                self.assertEqual(instalacion.estado_importador(folder), estado)
                _, copia = instalacion.instalar_importador(folder)
                self.assertEqual(copia.read_text(encoding="utf-8"), anterior)
                self.assertEqual(instalacion.estado_importador(folder), "actual")
            with self.assertRaisesRegex(ValueError, "Comp"):
                instalacion.instalar_importador(Path(d))

    def test_failed_update_keeps_original(self):
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d) / "Scripts/Comp"
            folder.mkdir(parents=True)
            ruta = folder / instalacion.NOMBRE
            ruta.write_text("-- bisagra: old", encoding="utf-8")
            with patch.object(
                instalacion.os, "replace", side_effect=PermissionError("sin permiso")
            ):
                with self.assertRaises(PermissionError):
                    instalacion.instalar_importador(folder)
            self.assertEqual(ruta.read_text(), "-- bisagra: old")
            self.assertEqual(len(list(folder.glob("*.bak"))), 1)

    @unittest.skipUnless(
        Path(r"C:\Program Files\Blackmagic Design\DaVinci Resolve\fuscript.exe").exists(),
        "Blackmagic interpreter required",
    )
    def test_graphical_launcher_with_relative_package_path(self):
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d) / "original"
            folder.mkdir()
            escribir_lanzador(folder, folder / "cargar_transform.lua")
            moved = Path(d) / "paquete movido"
            folder.rename(moved)
            folder = moved
            lanzador = folder / instalacion.NOMBRE
            codigo = (
                Path(__file__)
                .with_name("simulacion_lanzador_fusion.lua")
                .read_text(encoding="utf-8")
            )
            codigo = codigo.replace(
                "dofile=function()",
                'dofile=function(path) assert(path:gsub("\\\\","/")=='
                + json.dumps(str(folder / "cargar_transform.lua").replace("\\", "/"))
                + ");",
            )
            codigo = codigo.replace("@@LAUNCHER@@", json.dumps(str(lanzador))).replace(
                "@@REPORT@@", json.dumps(str(folder / "report.txt"))
            )
            (folder / "test.lua").write_text(codigo, encoding="utf-8")
            subprocess.run(
                [
                    r"C:\Program Files\Blackmagic Design\DaVinci Resolve\fuscript.exe",
                    str(folder / "test.lua"),
                ],
                capture_output=True,
                timeout=15,
            )
            self.assertEqual((folder / "report.txt").read_text(), "GRAPHICAL_IMPORT_OK")


class ExportarDatosGuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        aplicar_estilo(cls.app)

    def test_export_in_main_window_hides_analysis_and_keeps_action_visible(self):
        from bisagra_escritorio.aplicacion import Ventana

        with tempfile.TemporaryDirectory() as d:
            raiz = Path(d)
            job, filas = fixtures.FullSequenceTests().fixture(raiz)
            spec = json.loads((job / "run.json").read_text())
            spec["execution"] = {"reference_index": 1}
            estado = {"rows": filas, "raw_rows": filas, "spec": spec, "complete": True, "fps": 18}
            ajustes = QSettings(str(raiz / "settings.ini"), QSettings.IniFormat)
            with (
                patch.object(Ventana, "iniciar_tarea"),
                patch("bisagra_escritorio.panel_exportar_datos.QSettings", return_value=ajustes),
                patch(
                    "bisagra_escritorio.panel_exportar_datos.estabilizacion.abrir_estado",
                    return_value=estado,
                ),
                patch(
                    "bisagra_escritorio.panel_exportar_datos.carpetas_scripts",
                    return_value=[raiz / "Fusion/Scripts/Comp"],
                ),
            ):
                ventana = Ventana()
                ventana.resize(1100, 720)
                ventana.show()
                ventana.resultado = estado
                ventana.trabajo_activo = str(job)
                ventana.marcar_ocupado(False)
                QTest.mouseClick(ventana.botones_vista["datos"], Qt.LeftButton)
                for _ in range(4):
                    self.app.processEvents()
                panel = ventana.espacio_trabajo.currentWidget()
                self.assertIsInstance(panel, PanelExportarDatos)
                self.assertFalse(ventana.barra_estabilizacion.isVisible())
                self.assertFalse(ventana.boton_analizar.isVisible())
                self.assertFalse(ventana.linea_tiempo.isVisible())
                self.assertEqual(panel.button.text(), "Exportar datos para Fusion…")
                panel.zona.verticalScrollBar().setValue(panel.zona.verticalScrollBar().maximum())
                for _ in range(4):
                    self.app.processEvents()
                for punto in (
                    QPoint(0, 0),
                    QPoint(panel.button.width() - 1, panel.button.height() - 1),
                ):
                    self.assertTrue(panel.rect().contains(panel.button.mapTo(panel, punto)))
                self.assertIs(panel.button.parentWidget(), panel)
                Path("results").mkdir(exist_ok=True)
                ventana.grab().save("results/exportar_datos_integrado_qa.png")
                with patch.object(QFileDialog, "getExistingDirectory", return_value="") as selector:
                    QTest.mouseClick(panel.button, Qt.LeftButton)
                    selector.assert_called_once()
                ventana.ir_estabilizacion()
                self.app.processEvents()
                self.assertTrue(ventana.barra_estabilizacion.isVisible())
                ventana.close()
                self.app.processEvents()

    def test_guided_export_real_package_and_saved_install_path(self):
        with tempfile.TemporaryDirectory() as d:
            raiz = Path(d)
            job, filas = fixtures.FullSequenceTests().fixture(raiz)
            spec = json.loads((job / "run.json").read_text())
            spec["execution"] = {"reference_index": 1}
            from bisagra.entrada_salida import guardar_json_atomico

            guardar_json_atomico(job / "run.json", spec)
            estado = {"rows": filas, "raw_rows": filas, "spec": spec, "complete": True, "fps": 18}
            ajustes = QSettings(str(raiz / "settings.ini"), QSettings.IniFormat)
            with (
                patch("bisagra_escritorio.panel_exportar_datos.QSettings", return_value=ajustes),
                patch(
                    "bisagra_escritorio.panel_exportar_datos.estabilizacion.abrir_estado",
                    return_value=estado,
                ),
                patch(
                    "bisagra_escritorio.panel_exportar_datos.carpetas_scripts",
                    return_value=[raiz / "Fusion/Scripts/Comp"],
                ),
            ):
                panel = PanelExportarDatos(job)
                panel.resize(900, 850)
                panel.show()
                self.app.processEvents()
                panel.ruta_importador.setText(str(raiz / "manual/Scripts/Comp"))
                panel.comprobar_importador()
                panel.guardar_importador()
                self.assertFalse(panel.install.isEnabled())
                segundo = PanelExportarDatos(job)
                self.assertEqual(segundo.ruta_importador.text(), panel.ruta_importador.text())
                segundo.close()
                panel.kind.setCurrentIndex(2)
                self.assertTrue(panel.preparacion.isHidden())
                self.assertTrue(panel.siguiente.isHidden())
                panel.kind.setCurrentIndex(1)
                with patch.object(QFileDialog, "getExistingDirectory", return_value=str(raiz)):
                    panel.entregar()
                self.assertTrue(panel.tarea.wait(10000))
                self.app.processEvents()
                resultado = panel.ultimo_resultado
                self.assertIsNotNone(resultado, panel.estado.text())
                self.assertTrue(Path(resultado["script"]).exists())
                self.assertIn("cargar_transform.lua", panel.archivo_importar.text())
                self.assertIn(str(raiz / "source"), panel.datos_secuencia.text())
                self.assertNotIn(str(raiz / "source"), panel.guia.text())
                self.assertTrue(
                    (Path(resultado["file"]).parent / "LEEME - Importar en Fusion.txt").exists()
                )
                panel.copiar_archivo()
                self.assertEqual(self.app.clipboard().text(), resultado["script"])
                panel.kind.setCurrentIndex(0)
                with patch.object(QFileDialog, "getExistingDirectory", return_value=str(raiz)):
                    panel.entregar()
                self.assertTrue(panel.tarea.wait(10000))
                self.app.processEvents()
                self.assertIsNotNone(panel.ultimo_resultado, panel.estado.text())
                self.assertIn("cargar_planar_completa.lua", panel.archivo_importar.text())
                for _ in range(4):
                    self.app.processEvents()
                Path("results").mkdir(exist_ok=True)
                panel.grab().save("results/exportar_datos_fusion_qa.png")
                with (
                    patch.object(QFileDialog, "getExistingDirectory", return_value=str(raiz)),
                    patch(
                        "bisagra_escritorio.puente_planar.escribir_completo",
                        side_effect=ValueError("Revisa los cuadros pendientes"),
                    ),
                ):
                    panel.entregar()
                    self.assertTrue(panel.tarea.wait(10000))
                    self.app.processEvents()
                self.assertIsNone(panel.ultimo_resultado)
                self.assertTrue(panel.copiar_ruta.isHidden())
                self.assertTrue(panel.button.isEnabled())
                self.assertIn("Revisa los cuadros pendientes", panel.estado.text())
                panel.kind.setCurrentIndex(2)
                with patch.object(
                    QFileDialog, "getSaveFileName", return_value=(str(raiz / "datos.json"), "")
                ):
                    panel.entregar()
                self.assertTrue(panel.tarea.wait(10000))
                self.app.processEvents()
                self.assertEqual(len(json.loads((raiz / "datos.json").read_text())["frames"]), 3)
                self.assertTrue(panel.copiar_ruta.isHidden())
                panel.kind.setCurrentIndex(0)
                self.assertEqual(panel.estado.text(), "")
                panel.close()


if __name__ == "__main__":
    unittest.main()
