"""Interaction, source identity and project/transfer regressions for desktop work."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import json
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np
import test_revision_estabilizacion as fixtures
from PySide6.QtCore import Qt
from PySide6.QtMultimedia import QMediaPlayer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog

from bisagra.entrada_salida import inventario
from bisagra_escritorio import estabilizacion, motor, previsualizacion, proyecto
from bisagra_escritorio.panel_exportar_datos import escribir_datos, escribir_lanzador


class PublicationDataTests(unittest.TestCase):
    def test_project_does_not_save_a_job_without_a_manifest(self):
        with tempfile.TemporaryDirectory() as d:
            raiz = Path(d)
            ruta = raiz / "project.bisagra"
            with self.assertRaisesRegex(ValueError, "falta el análisis"):
                proyecto.guardar(ruta, {"source": str(raiz / "source")}, raiz / "failed-job")
            self.assertFalse(ruta.exists())

    def test_cache_is_bounded_and_original_changes_are_rejected_on_hits(self):
        cache = previsualizacion.CacheFotogramas(8)
        cache.put("a", 1, 4)
        cache.put("b", 2, 4)
        cache.get("a")
        cache.put("c", 3, 4)
        self.assertIsNone(cache.get("b"))
        self.assertEqual(cache.bytes, 8)
        with tempfile.TemporaryDirectory() as d:
            raiz = Path(d)
            ruta = raiz / "0000.png"
            cv2.imwrite(str(ruta), np.zeros((10, 10), np.uint8))
            entrada = inventario(raiz)[0]
            lector = unittest.mock.Mock(return_value=(np.ones((2, 2)), {}))
            previsualizacion.analisis_reducido(raiz, entrada, 100, lector)
            previsualizacion.analisis_reducido(raiz, entrada, 100, lector)
            self.assertEqual(lector.call_count, 1)
            ruta.write_bytes(b"changed original")
            with self.assertRaises(ValueError):
                previsualizacion.analisis_reducido(raiz, entrada, 100, lector)

    def test_preview_map_preserves_pixel_centers_with_odd_dimensions(self):
        fuente = (3040, 4056)
        reduced = (899, 1200)
        m = previsualizacion.mapa_pixeles(fuente, reduced)
        np.testing.assert_allclose(
            m @ [(reduced[1] - 1) / 2, (reduced[0] - 1) / 2, 1],
            [(fuente[1] - 1) / 2, (fuente[0] - 1) / 2, 1],
        )
        fila = {"status": "accepted", "matrix_source_to_reference_original": np.eye(3).tolist()}
        s = {
            "crop": [0, 0, 4056, 3040],
            "rotation": 0,
            "pad_right": 0,
            "pad_bottom": 0,
            "fps": "18",
            "preset": "h264",
            "rejected": "stop",
        }
        imagen, vacio = previsualizacion.representacion(
            np.full((*reduced, 3), 100, np.uint8), fila, fuente, s
        )
        self.assertLessEqual(imagen.shape[1], 1000)
        self.assertLessEqual(imagen.shape[0], 700)
        self.assertLess(vacio, 0.01)

    def test_project_and_tracking_data_preserve_estimates_and_are_fps_independent(self):
        with tempfile.TemporaryDirectory() as d:
            raiz = Path(d)
            propuesta = fixtures.EstabilizacionTests().propuesta(raiz / "source", 4)
            trabajo = raiz / "job"
            motor.ejecutar(
                propuesta,
                [0],
                trabajo,
                2,
                18,
                {"ffmpeg": None, "encoder": "libx264"},
                lambda *a: None,
                estabilizacion.Control(),
                crear_previsualizacion=False,
            )
            raw = (trabajo / "analysis" / "batch_000000.json").read_bytes()
            ruta = raiz / "example.bisagra"
            proyecto.guardar(ruta, {"source": str(raiz / "source"), "playback_fps": 24}, trabajo)
            loaded = proyecto.cargar(ruta)
            self.assertEqual(loaded["job"], str(trabajo))
            self.assertEqual(loaded["configuracion"]["playback_fps"], 24)
            with self.assertRaises(ValueError):
                proyecto.guardar(
                    raiz / "source" / "bad.bisagra", {"source": str(raiz / "source")}, trabajo
                )
            for tipo in ("json", "csv"):
                self.assertEqual(
                    escribir_datos(trabajo, raiz / ("seguimiento." + tipo), tipo)["frames"], 4
                )
            datos = json.loads((raiz / "seguimiento.json").read_text())
            self.assertNotIn("fps", datos)
            self.assertIn("independent", datos["time_basis"])
            self.assertEqual([r["source_index"] for r in datos["frames"]], list(range(4)))
            self.assertEqual((trabajo / "analysis" / "batch_000000.json").read_bytes(), raw)

    def test_live_frame_cache_without_video_encoding_preserves_tracking(self):
        with tempfile.TemporaryDirectory() as d:
            raiz = Path(d)
            propuesta = fixtures.EstabilizacionTests().propuesta(raiz / "source", 4)
            trabajo = raiz / "job"
            with patch.object(
                motor, "Video", side_effect=AssertionError("No MP4 encoder expected")
            ):
                estado = motor.ejecutar(
                    propuesta,
                    [0],
                    trabajo,
                    2,
                    18,
                    {"ffmpeg": None, "encoder": "libx264"},
                    lambda *a: None,
                    estabilizacion.Control(),
                    crear_previsualizacion=False,
                    previsualizacion_en_vivo=True,
                )
            self.assertTrue(estado["complete"])
            self.assertIsNotNone(previsualizacion.par_guardado(trabajo, estado["rows"][0]))
            self.assertFalse(estado["preview_available"])


class PublicationInterfaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.aplicacion = QApplication.instance() or QApplication([])

    def wait(self, condition):
        deadline = time.monotonic() + 10
        while not condition():
            self.aplicacion.processEvents()
            QTest.qWait(5)
            self.assertLess(time.monotonic(), deadline)
        self.aplicacion.processEvents()

    def test_source_selector_belongs_to_visible_tab_and_loads_folder(self):
        from bisagra_escritorio.aplicacion import Ventana

        with patch.object(Ventana, "iniciar_tarea"):
            w = Ventana()
            w.show()
            self.aplicacion.processEvents()
            try:
                tabs = w.opciones_etapa
                fuente_page = tabs.widget(0).widget()
                self.assertEqual(tabs.widget(0).objectName(), "opciones_fuente")
                for control in (w.fuente, w.elegir, w.cargar_secuencia):
                    self.assertIs(control.parentWidget(), fuente_page)
                    self.assertTrue(control.isVisible())
                    self.assertTrue(fuente_page.rect().contains(control.geometry()))
                self.assertIs(w.boton_analizar.parentWidget(), w.barra_estabilizacion)
                self.assertTrue(w.boton_analizar.isVisible())
                QTest.mouseClick(w.botones_vista["estabilizacion"], Qt.LeftButton)
                self.aplicacion.processEvents()
                self.assertFalse(w.elegir.isVisible())
                self.assertTrue(w.boton_analizar.isVisible())
                self.assertFalse(w.abrir.isVisible())
                QTest.mouseClick(w.botones_vista["fuente"], Qt.LeftButton)
                self.aplicacion.processEvents()
                with (
                    patch.object(QFileDialog, "getExistingDirectory", return_value="C:/scans"),
                    patch.object(w, "cargar_inventario") as load,
                ):
                    QTest.mouseClick(w.elegir, Qt.LeftButton)
                self.assertEqual(w.fuente.text(), "C:/scans")
                load.assert_called_once_with()
            finally:
                w.close()
                self.aplicacion.processEvents()

    def test_missing_job_recovers_source_and_configuration(self):
        from bisagra_escritorio.aplicacion import Ventana

        hardware = {
            "encoder": "libx264",
            "ffmpeg": None,
            "recommended_workers": 2,
            "logical_cpus": 2,
            "gpu": "test CPU",
        }
        with (
            tempfile.TemporaryDirectory() as d,
            patch.object(motor, "detectar_equipo", return_value=hardware),
        ):
            raiz = Path(d)
            fuente = raiz / "source"
            fuente.mkdir()
            for i in range(4):
                cv2.imwrite(str(fuente / f"{i:05d}.png"), np.zeros((20, 20), np.uint8))
            ruta = raiz / "project.bisagra"
            proyecto.guardar(ruta, {"source": str(fuente), "reference": 2, "playback_fps": 24})
            datos = proyecto.cargar(ruta)
            datos["trabajo"] = str(raiz / "failed-job")
            ruta.write_text(json.dumps(datos), encoding="utf-8")
            antes = ruta.read_bytes()
            w = Ventana()
            w.show()
            self.wait(lambda: not w.trabajador.isRunning())
            try:
                with (
                    patch.object(QFileDialog, "getOpenFileName", return_value=(str(ruta), "")),
                    patch.object(w, "mostrar_error") as mostrar_error,
                ):
                    w.abrir_proyecto()
                    self.wait(lambda: not w.trabajador.isRunning() and not w._cargando_proyecto)
                    mostrar_error.assert_not_called()
                self.assertEqual(w.secuencia["root"], str(fuente.resolve()))
                self.assertEqual(w.indice_referencia.value(), 2)
                self.assertEqual(w.fps.value(), 24)
                self.assertIsNone(w.trabajo_activo)
                self.assertIn("Proyecto recuperado", w.estado.text())
                self.assertEqual(ruta.read_bytes(), antes)
                with patch.object(w, "mostrar_error") as error_guardado:
                    w.guardar_proyecto()
                    error_guardado.assert_called_once()
                    self.assertIn("No se sobrescribió", error_guardado.call_args.args[0])
                self.assertEqual(ruta.read_bytes(), antes)
            finally:
                w.close()
                self.aplicacion.processEvents()

    def test_detect_switch_processing_and_start_preserves_references(self):
        from PySide6.QtWidgets import QMessageBox

        from bisagra_escritorio.aplicacion import Ventana

        hardware = {
            "encoder": "libx264",
            "ffmpeg": None,
            "recommended_workers": 2,
            "logical_cpus": 2,
            "gpu": "test CPU",
        }
        with (
            tempfile.TemporaryDirectory() as d,
            patch.object(motor, "detectar_equipo", return_value=hardware),
        ):
            raiz = Path(d)
            fixtures.EstabilizacionTests().propuesta(raiz / "source", 4)
            w = Ventana()
            w.show()
            self.wait(lambda: not w.trabajador.isRunning())
            try:
                w.fuente.setText(str(raiz / "source"))
                w.cargar_inventario()
                self.wait(lambda: not w.trabajador.isRunning())
                QTest.mouseClick(w.detectar_referencias, Qt.LeftButton)
                self.wait(lambda: not w.trabajador.isRunning())
                propuesta = w.propuesta
                self.assertIsNotNone(propuesta)
                self.assertGreater(w.referencias.rowCount(), 0)
                w.referencias.item(0, 0).setCheckState(Qt.Checked)
                # Inactive range fields and equivalent paths do not change the job.
                w.cantidad.setValue(3)
                w.fuente.setText(str(raiz / "source") + "/")
                self.assertIs(w.propuesta, propuesta)
                QTest.mouseClick(w.botones_vista["estabilizacion"], Qt.LeftButton)
                self.aplicacion.processEvents()
                w.fps.setValue(24)
                w.tareas_simultaneas.setValue(1)
                with (
                    patch.object(w, "iniciar_tarea") as inicio,
                    patch.object(QMessageBox, "information") as mensaje,
                ):
                    QTest.mouseClick(w.boton_analizar, Qt.LeftButton)
                    inicio.assert_called_once()
                    mensaje.assert_not_called()
                self.assertIs(w.propuesta, propuesta)
                # A real calibration change clears both the proposal and old boxes.
                w.reloj_observacion.stop()
                w.terminar_tarea()
                w.indice_referencia.setValue(1)
                self.assertIsNone(w.propuesta)
                self.assertIsNone(w.imagen_previsualizacion)
                with patch.object(QMessageBox, "information") as mensaje:
                    w.analizar()
                    self.assertIn("Cambió el fotograma de referencia", mensaje.call_args.args[2])
            finally:
                w.reloj_observacion.stop()
                w.close()
                self.aplicacion.processEvents()

    def test_preview_keeps_controls_active_and_discards_stale_requests(self):
        from bisagra_escritorio.dialogo_exportar_video import DialogoExportarVideo

        with tempfile.TemporaryDirectory() as d:
            raiz = Path(d)
            propuesta = fixtures.EstabilizacionTests().propuesta(raiz / "source", 4)
            trabajo = raiz / "job"
            motor.ejecutar(
                propuesta,
                [0],
                trabajo,
                2,
                18,
                {"ffmpeg": None, "encoder": "libx264"},
                lambda *a: None,
                estabilizacion.Control(),
                crear_previsualizacion=False,
            )
            iniciado = threading.Event()
            release = threading.Event()
            shown = []

            def color(*args):
                iniciado.set()
                release.wait(5)
                return np.full((600, 800, 3), 100, np.uint8)

            with patch.object(previsualizacion, "color", side_effect=color):
                dialogo = DialogoExportarVideo(trabajo)
                original = dialogo.mostrar_previsualizacion
                dialogo.mostrar_previsualizacion = lambda r: (
                    shown.append(r[3]["rotation"]),
                    original(r),
                )
                dialogo.show()
                self.wait(iniciado.is_set)
                self.assertTrue(dialogo.angulo.isEnabled())
                dialogo.angulo.setValue(20)
                dialogo.angulo.setValue(40)
                release.set()
                self.wait(
                    lambda: (
                        bool(shown)
                        and not dialogo._lector_vista.isRunning()
                        and not dialogo.reloj.isActive()
                    )
                )
                self.assertEqual(shown, [40])
                dialogo.close()
                self.aplicacion.processEvents()

    def test_review_is_embedded_and_drag_does_not_rebuild_images_or_queue(self):
        from bisagra_escritorio.aplicacion import Ventana

        hardware = {
            "encoder": "libx264",
            "ffmpeg": None,
            "recommended_workers": 2,
            "logical_cpus": 2,
            "gpu": "test CPU",
        }
        with (
            tempfile.TemporaryDirectory() as d,
            patch.object(motor, "detectar_equipo", return_value=hardware),
        ):
            raiz = Path(d)
            propuesta = fixtures.EstabilizacionTests().propuesta(raiz / "source", 4)
            trabajo = raiz / "job"
            estado = motor.ejecutar(
                propuesta,
                [0],
                trabajo,
                2,
                18,
                hardware,
                lambda *a: None,
                estabilizacion.Control(),
                crear_previsualizacion=False,
            )
            w = Ventana()
            w.show()
            self.wait(lambda: not w.trabajador.isRunning())
            w.mostrar_resultado(estado)
            self.wait(lambda: not w._lector_fotogramas.isRunning())
            w.revisar_fotograma()
            panel = w.espacio_trabajo.currentWidget()
            self.wait(lambda: not panel.cargando and not panel.trabajador.isRunning())
            self.assertFalse(panel.isWindow())
            elemento = panel.tabla_cola.item(0, 0)
            imagen = panel.despues.imagen_qt
            with (
                patch.object(
                    cv2, "warpAffine", side_effect=AssertionError("No CPU image warp during drag")
                ),
                patch.object(
                    cv2, "Canny", side_effect=AssertionError("No edge recalculation during drag")
                ),
            ):
                for i in range(100):
                    panel.dx.setValue(i * 0.1)
            self.assertIs(panel.despues.imagen_qt, imagen)
            self.assertIs(panel.tabla_cola.item(0, 0), elemento)
            self.assertTrue(panel.sin_guardar)
            panel.sin_guardar = False
            w.mostrar_inicio()
            w.reloj_observacion.stop()
            w.close()
            self.aplicacion.processEvents()

    def test_export_mirrors_and_padding_controls_update_final_view_and_persist(self):
        from bisagra_escritorio import exportacion
        from bisagra_escritorio.dialogo_exportar_video import DialogoExportarVideo

        with tempfile.TemporaryDirectory() as d:
            raiz = Path(d)
            propuesta = fixtures.EstabilizacionTests().propuesta(raiz / "source", 4)
            trabajo = raiz / "job"
            motor.ejecutar(
                propuesta,
                [0],
                trabajo,
                2,
                18,
                {"ffmpeg": None, "encoder": "libx264"},
                lambda *a: None,
                estabilizacion.Control(),
                crear_previsualizacion=False,
            )
            imagen = np.zeros((600, 800, 3), np.uint8)
            imagen[:300, :400] = 255
            with patch.object(previsualizacion, "color", return_value=imagen):
                dialogo = DialogoExportarVideo(trabajo)
                dialogo.show()
                try:
                    self.wait(
                        lambda: (
                            dialogo.imagen_salida is not None
                            and not dialogo._lector_vista.isRunning()
                        )
                    )
                    dialogo.establecer_recorte([10, 20, 600, 400])
                    dialogo.margen_inferior.setValue(40)
                    dialogo.reflejar_horizontal.setChecked(True)
                    dialogo.reflejar_vertical.setChecked(True)
                    dialogo.pestanas.setCurrentIndex(1)
                    self.wait(
                        lambda: (
                            not dialogo.reloj.isActive() and not dialogo._lector_vista.isRunning()
                        )
                    )
                    self.assertEqual(dialogo.imagen_salida.height(), 440)
                    self.assertEqual(
                        dialogo.imagen_salida.pixelColor(0, 439).getRgb()[:3], (190, 45, 150)
                    )
                    QTest.mouseClick(dialogo.boton_quitar_margenes, Qt.LeftButton)
                    self.wait(
                        lambda: (
                            not dialogo.reloj.isActive() and not dialogo._lector_vista.isRunning()
                        )
                    )
                    self.assertEqual(dialogo.imagen_salida.height(), 400)
                    self.assertEqual(dialogo.valores()["crop"], [10, 20, 600, 400])
                    dialogo.guardar_ajustes()
                    guardado = exportacion.cargar_ajustes(trabajo)
                    self.assertTrue(guardado["flip_horizontal"])
                    self.assertTrue(guardado["flip_vertical"])
                    self.assertEqual(guardado["pad_bottom"], 0)
                finally:
                    self.wait(lambda: not dialogo._lector_vista.isRunning())
                    dialogo.close()
                    self.aplicacion.processEvents()

    def test_project_reopens_configuration_without_rewriting_it_and_seek_uses_indices(self):
        from bisagra_escritorio.aplicacion import Ventana

        hardware = {
            "encoder": "libx264",
            "ffmpeg": None,
            "recommended_workers": 2,
            "logical_cpus": 2,
            "gpu": "test CPU",
        }
        with (
            tempfile.TemporaryDirectory() as d,
            patch.object(motor, "detectar_equipo", return_value=hardware),
        ):
            raiz = Path(d)
            propuesta = fixtures.EstabilizacionTests().propuesta(raiz / "source", 4)
            trabajo = raiz / "job"
            ruta = raiz / "project.bisagra"
            estado = motor.ejecutar(
                propuesta,
                [0],
                trabajo,
                2,
                18,
                hardware,
                lambda *a: None,
                estabilizacion.Control(),
                crear_previsualizacion=False,
            )
            w = Ventana()
            w.show()
            self.wait(lambda: not w.trabajador.isRunning())
            w.mostrar_resultado(estado)
            self.wait(lambda: not w._lector_fotogramas.isRunning())
            w.fps.setValue(24)
            with patch.object(QFileDialog, "getSaveFileName", return_value=(str(ruta), "")):
                w.guardar_proyecto()
            antes = ruta.read_bytes()
            w.fps.setValue(18)
            with patch.object(QFileDialog, "getOpenFileName", return_value=(str(ruta), "")):
                w.abrir_proyecto()
            self.wait(lambda: not w.trabajador.isRunning() and not w._cargando_proyecto)
            self.wait(lambda: not w._lector_fotogramas.isRunning())
            self.assertEqual(w.fps.value(), 24)
            self.assertEqual(w.resultado["fps"], 18)
            self.assertEqual(ruta.read_bytes(), antes)
            w.alternar_reproduccion()
            self.assertEqual(w._reloj_fotogramas.interval(), 42)
            w.buscar_fotograma(2)
            self.wait(lambda: not w._lector_fotogramas.isRunning())
            self.assertEqual(w.ordinal_elegido, 2)
            self.assertEqual(w.deslizador.maximum(), 3)
            self.assertTrue(w._reloj_fotogramas.isActive())
            w.pausar_reproduccion()
            # A prepared movie uses the video player; its position maps to frame indices.
            w.resultado["preview_available"] = True
            with (
                patch.object(w.reproductor, "setSource") as fuente,
                patch.object(w.reproductor, "play") as play,
            ):
                w.alternar_reproduccion()
                play.assert_called_once()
                fuente.assert_called_once()
                self.assertEqual(w.visor.currentIndex(), 1)
                self.assertFalse(w._reloj_fotogramas.isActive())
            w.actualizar_posicion(round(1000 / 18))
            self.assertEqual(w.ordinal_elegido, 1)
            self.assertEqual(w.deslizador.value(), 1)
            w.reloj_observacion.stop()
            w.close()
            self.aplicacion.processEvents()

    def test_framing_motion_preview_uses_current_settings_and_skips_exclusions(self):
        from bisagra_escritorio import revision
        from bisagra_escritorio.dialogo_exportar_video import DialogoExportarVideo

        with tempfile.TemporaryDirectory() as d:
            raiz = Path(d)
            propuesta = fixtures.EstabilizacionTests().propuesta(raiz / "source", 4)
            trabajo = raiz / "job"
            estado = motor.ejecutar(
                propuesta,
                [0],
                trabajo,
                2,
                18,
                {"ffmpeg": None, "encoder": "libx264"},
                lambda *a: None,
                estabilizacion.Control(),
                crear_previsualizacion=False,
            )
            revision.guardar_decision(
                trabajo, estado["rows"][1], "exclude", "Test temporal mapping"
            )
            with patch.object(
                previsualizacion, "color", return_value=np.full((600, 800, 3), 100, np.uint8)
            ):
                dialogo = DialogoExportarVideo(trabajo)
                dialogo.show()
                try:
                    self.wait(
                        lambda: (
                            dialogo.imagen_salida is not None
                            and not dialogo._lector_vista.isRunning()
                        )
                    )
                    dialogo.angulo.setValue(1)
                    dialogo.reflejar_horizontal.setChecked(True)
                    dialogo.reflejar_vertical.setChecked(True)
                    dialogo.establecer_recorte([10, 20, 600, 400])
                    dialogo.fps.setText("24")
                    self.wait(
                        lambda: (
                            not dialogo.reloj.isActive() and not dialogo._lector_vista.isRunning()
                        )
                    )
                    resultado = {"path": str(raiz / "preview.mp4"), "frames": 3, "fps": "24"}
                    with (
                        patch.object(
                            previsualizacion, "preparar_movimiento", return_value=resultado
                        ) as build,
                        patch.object(dialogo.reproductor, "setSource"),
                        patch.object(dialogo.reproductor, "play") as play,
                    ):
                        QTest.mouseClick(dialogo.reproducir_movimiento, Qt.LeftButton)
                        self.wait(
                            lambda: dialogo.tarea is not None and not dialogo.tarea.isRunning()
                        )
                        play.assert_called_once()
                        self.assertEqual(dialogo.visor_salida.currentIndex(), 1)
                        self.assertEqual([r["ordinal"] for r in build.call_args.args[2]], [0, 2, 3])
                        self.assertEqual(build.call_args.args[4], dialogo.valores())
                        dialogo.posicion_movimiento(round(1000 / 24))
                        self.assertEqual(dialogo.fotograma.value(), 2)
                        self.assertEqual(dialogo.deslizador_movimiento.value(), 2)
                        with patch.object(dialogo.reproductor, "setPosition") as posicion:
                            dialogo.buscar_movimiento(3)
                            posicion.assert_called_with(round(2000 / 24))
                        with (
                            patch.object(
                                dialogo.reproductor,
                                "playbackState",
                                return_value=QMediaPlayer.PlayingState,
                            ),
                            patch.object(dialogo.reproductor, "pause") as pausa,
                            patch.object(dialogo.reproductor, "setPosition") as posicion,
                        ):
                            dialogo.buscar_movimiento(2)
                            posicion.assert_called_with(round(1000 / 24))
                            pausa.assert_not_called()
                            dialogo.iniciar_busqueda()
                            self.assertTrue(dialogo._intencion_busqueda)
                            dialogo.detener_reproduccion()
                            play.reset_mock()
                            dialogo.terminar_busqueda()
                            play.assert_not_called()
                            with patch.object(dialogo, "preparar_reproduccion") as preparar:
                                dialogo._indices_video = [2, 3]
                                dialogo.deslizador_movimiento.setSliderDown(True)
                                dialogo.buscar_movimiento(0)
                                preparar.assert_not_called()
                                dialogo.deslizador_movimiento.setSliderDown(False)
                                preparar.assert_called_once()
                            dialogo._indices_video = [0, 2, 3]
                        dialogo.reflejar_horizontal.setChecked(False)
                        self.assertEqual(dialogo.visor_salida.currentIndex(), 0)
                        self.wait(
                            lambda: (
                                not dialogo.reloj.isActive()
                                and not dialogo._lector_vista.isRunning()
                            )
                        )
                        QTest.mouseClick(dialogo.reproducir_movimiento, Qt.LeftButton)
                        self.wait(lambda: not dialogo.tarea.isRunning())
                        self.assertEqual(build.call_count, 2)
                        self.assertFalse(build.call_args.args[4]["flip_horizontal"])
                        dialogo.resize(1024, 600)
                        self.aplicacion.processEvents()
                        self.assertLessEqual(dialogo.width(), 1024)
                        self.assertLessEqual(dialogo.height(), 600)
                        self.assertTrue(dialogo.boton_exportar.isVisible())
                        self.assertTrue(
                            dialogo.rect().contains(
                                dialogo.boton_exportar.mapTo(
                                    dialogo, dialogo.boton_exportar.rect().center()
                                )
                            )
                        )
                        with patch.object(dialogo, "iniciar_tarea") as iniciar:
                            dialogo.preparar_reproduccion()
                            receptor = iniciar.call_args.args[1]
                            dialogo.detener_reproduccion()
                            play.reset_mock()
                            receptor(resultado)
                            play.assert_not_called()
                            self.assertEqual(
                                dialogo.reproducir_movimiento.accessibleName(), "Reproducir"
                            )
                finally:
                    self.wait(lambda: not dialogo._lector_vista.isRunning())
                    dialogo.close()
                    self.aplicacion.processEvents()


class FusionLauncherTests(unittest.TestCase):
    @unittest.skipUnless(
        Path(r"C:\Program Files\Blackmagic Design\DaVinci Resolve\fuscript.exe").exists(),
        "Native Lua required",
    )
    def test_graphical_import_pumps_one_block_per_event_and_resumes(self):
        with tempfile.TemporaryDirectory() as d:
            raiz = Path(d)
            lanzador = escribir_lanzador(raiz, raiz / "loader.lua")
            informe = raiz / "report.txt"
            harness = (
                Path(__file__)
                .with_name("simulacion_lanzador_fusion.lua")
                .read_text()
                .replace("@@LAUNCHER@@", json.dumps(str(lanzador)))
                .replace("@@REPORT@@", json.dumps(str(informe)))
            )
            archivo_lua = raiz / "test.lua"
            archivo_lua.write_text(harness)
            subprocess.run(
                [
                    r"C:\Program Files\Blackmagic Design\DaVinci Resolve\fuscript.exe",
                    str(archivo_lua),
                ],
                capture_output=True,
                timeout=10,
            )
            self.assertEqual(informe.read_text(), "GRAPHICAL_IMPORT_OK")


if __name__ == "__main__":
    unittest.main()
