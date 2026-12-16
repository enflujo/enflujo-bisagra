"""Exercise real Qt review actions, scope boundaries and unsaved adjustments."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import json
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
from PySide6.QtGui import QFont, QFontDatabase
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from bisagra.entrada_salida import guardar_json_atomico
from bisagra_escritorio import estabilizacion, motor, revision
from bisagra_escritorio.dialogo_revision import DialogoRevision


class ReviewWorkspaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.aplicacion = QApplication.instance() or QApplication([])
        ruta = Path("C:/Windows/Fonts/segoeui.ttf")
        if ruta.exists():
            font = QFontDatabase.addApplicationFont(str(ruta))
            if font >= 0:
                cls.aplicacion.setFont(QFont(QFontDatabase.applicationFontFamilies(font)[0], 9))

    def wait_ready(self):
        deadline = time.monotonic() + 10
        while self.dialog.cargando or self.dialog.trabajador.isRunning():
            self.aplicacion.processEvents()
            QTest.qWait(10)
            self.assertLess(time.monotonic(), deadline)
        self.aplicacion.processEvents()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        raiz = Path(self.tmp.name)
        propuesta = fixtures.EstabilizacionTests().propuesta(raiz / "source", 6)
        self.trabajo = raiz / "job"
        motor.ejecutar(
            propuesta,
            [0],
            self.trabajo,
            2,
            18,
            {"ffmpeg": None, "encoder": "libx264"},
            lambda *a: None,
            estabilizacion.Control(),
            crear_previsualizacion=False,
        )
        self.batch = self.trabajo / "analysis" / "batch_000000.json"
        filas = json.loads(self.batch.read_text())
        for i, fila in enumerate(filas):
            fila["warnings"] = ["large_physical_jump_verify_segment"] if i in (0, 1, 4) else []
            if i in (2, 5):
                fila.update(
                    status="review",
                    reason="no_physical_reference",
                    matrix=None,
                    matrix_source_to_reference_original=None,
                )
        guardar_json_atomico(self.batch, filas)
        self.original = self.batch.read_bytes()
        self.dialog = DialogoRevision(str(self.trabajo), 0, scope_ordinals=[0, 1, 2])
        self.dialog.show()
        self.wait_ready()
        self.dialog.filtro_cola.setCurrentIndex(2)
        self.wait_ready()

    def tearDown(self):
        self.wait_ready()
        self.dialog.sin_guardar = False
        self.dialog.close()
        self.aplicacion.processEvents()
        self.tmp.cleanup()

    def test_scope_validation_queue_and_explicit_completion(self):
        d = self.dialog
        self.assertEqual(d.cola, [0, 1, 2])
        self.assertIn("3 pendientes", d.resumen.text())
        QTest.mouseClick(d.aprobar, Qt.LeftButton)
        self.wait_ready()
        self.assertEqual(d.fila["ordinal"], 1)
        self.assertEqual(revision.estado_revision(d.filas[0]), "approve")
        self.assertIn("2 pendientes", d.resumen.text())
        self.assertIn("VALIDADO", d.tabla_cola.item(0, 1).text())
        d.guardar_decision("approve")
        self.wait_ready()
        self.assertEqual(d.fila["ordinal"], 2)
        self.assertFalse(d.aprobar.isEnabled())
        self.assertIn("No hay estimación válida", d.ayuda_accion.text())
        d.dx.setValue(3)
        self.assertIn("SIN GUARDAR", d.descripcion.text())
        d.guardar_decision("manual")
        self.wait_ready()
        self.assertIn("REVISIÓN TERMINADA", d.resumen.text())
        self.assertIn("2 pendientes en todo", d.resumen.text())
        self.assertFalse(d.siguiente_pendiente.isEnabled())
        self.assertEqual(d.fila["ordinal"], 2)
        self.assertEqual(d.tabla_cola.rowCount(), 3)
        self.assertIn("VALIDADO", d.descripcion.text())
        self.assertEqual(d.fotograma.maximum(), 2)
        d.fotograma.setValue(5)
        d.ir_a()
        self.assertEqual(d.fila["ordinal"], 2)
        self.assertEqual(self.batch.read_bytes(), self.original)

    def test_ventana_pequena_conserva_visibles_las_acciones(self):
        d = self.dialog
        d.resize(1024, 600)
        self.aplicacion.processEvents()
        self.assertLessEqual(d.width(), 1024)
        self.assertLessEqual(d.height(), 600)
        self.assertTrue(d.aprobar.isVisible())
        self.assertTrue(d.rect().contains(d.aprobar.mapTo(d, d.aprobar.rect().center())))
        d.dx.setValue(2)
        self.assertIn("Ajuste sin guardar", d.decision_guardada.text())
        self.assertTrue(d.decision_guardada.isVisible())
        self.assertTrue(d.ajuste_manual.isEnabled())
        self.assertTrue(d.ajuste_manual.property("principal"))
        d.sin_guardar = False

    def test_dirty_adjustment_cannot_be_approved_or_lost_silently(self):
        d = self.dialog
        d.dx.setValue(4)
        self.assertFalse(d.aprobar.isEnabled())
        self.assertTrue(d.ajuste_manual.isEnabled())
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Cancel):
            d.navegar(1)
        self.assertEqual(d.fila["ordinal"], 0)
        self.assertTrue(d.sin_guardar)
        with patch.object(d, "buscar_pendiente"):
            d.guardar_decision("manual")
            self.assertFalse(d.sin_guardar)
            self.assertIn("VALIDADO", d.descripcion.text())
            d.guardar_decision("keep")
            self.assertEqual(d.dx.value(), 0)
            self.assertIn("RESUELTO", d.descripcion.text())
            d.guardar_decision("exclude")
            self.assertIn("EXCLUIDO", d.descripcion.text())
            d.guardar_decision("pending")
            self.assertIn("AVISO", d.descripcion.text())
            self.assertIn("3 pendientes", d.resumen.text())
        self.assertFalse(d.pendientes.isEnabled())
        self.assertEqual(self.batch.read_bytes(), self.original)

    def test_navigation_reuses_queue_items_and_reference_overlay(self):
        d = self.dialog
        elemento = d.tabla_cola.item(0, 0)
        superposicion = d.despues.superposicion
        with (
            patch.object(
                d.tabla_cola,
                "setItem",
                side_effect=AssertionError("Do not rebuild queue on navigation"),
            ),
            patch.object(
                cv2, "Canny", side_effect=AssertionError("Reference overlay must be reused")
            ),
        ):
            d.navegar(1)
            self.wait_ready()
        self.assertIs(d.tabla_cola.item(0, 0), elemento)
        self.assertIs(d.despues.superposicion, superposicion)
        self.assertEqual(d.tabla_cola.currentRow(), 1)

    def test_validacion_multiple_atomica_y_flechas_precisas(self):
        from PySide6.QtCore import QItemSelectionModel

        d = self.dialog
        QTest.keyClick(d.despues, Qt.Key_Right, Qt.ControlModifier)
        escala = d.calibracion["reference_meta"]["analysis_to_original"][0][0]
        self.assertAlmostEqual(d.dx.value(), round(0.1 * escala, 3))
        self.assertTrue(d.sin_guardar)
        self.assertFalse(d.validar_seleccion.isEnabled())
        d.sin_guardar = False
        d.restaurar_vista()
        d.actualizar_etiquetas()
        seleccion = d.tabla_cola.selectionModel()
        for fila in (0, 1):
            seleccion.select(
                d.tabla_cola.model().index(fila, 0),
                QItemSelectionModel.Select | QItemSelectionModel.Rows,
            )
        QTest.mouseClick(d.validar_seleccion, Qt.LeftButton)
        self.wait_ready()
        self.assertEqual(
            [revision.estado_revision(r) for r in d.filas], ["approve", "approve", "review"]
        )
        self.assertEqual(d.fila["ordinal"], 2)
        ruta = self.trabajo / "analysis" / "review_decisions.json"
        antes = ruta.read_bytes()
        with self.assertRaisesRegex(ValueError, "No hay"):
            revision.guardar_decisiones(
                self.trabajo, [d.originales[0], d.originales[2]], "approve", "Revisión múltiple"
            )
        self.assertEqual(ruta.read_bytes(), antes)
        self.assertEqual(self.batch.read_bytes(), self.original)

    def test_uncorrected_filter_does_not_require_approving_valid_warnings(self):
        d = self.dialog
        d.filtro_cola.setCurrentIndex(0)
        self.wait_ready()
        self.assertEqual(d.fila["ordinal"], 2)
        self.assertEqual(d.cola, [2])
        self.assertIn("1 sin corrección", d.resumen.text())
        self.assertIn("2 avisos con corrección", d.resumen.text())
        d.guardar_decision("keep")
        self.wait_ready()
        self.assertEqual(d.fila["ordinal"], 2)
        self.assertFalse(d.siguiente_pendiente.isEnabled())
        self.assertTrue(revision.necesita_revision(d.filas[0]))
        self.assertTrue(revision.necesita_revision(d.filas[1]))
        d.filtro_cola.setCurrentIndex(1)
        self.wait_ready()
        self.assertEqual(d.cola, [0, 1])
        self.assertEqual(d.fila["ordinal"], 0)
        d.buscar_pendiente()
        self.wait_ready()
        self.assertEqual(d.fila["ordinal"], 1)

    def test_review_without_selected_frame_prioritizes_missing_corrections(self):
        d = DialogoRevision(str(self.trabajo), scope_ordinals=[0, 1, 2])
        d.show()
        deadline = time.monotonic() + 10
        try:
            while d.cargando or d.trabajador.isRunning():
                self.aplicacion.processEvents()
                QTest.qWait(5)
                self.assertLess(time.monotonic(), deadline)
            self.assertEqual(d.filtro_cola.currentIndex(), 0)
            self.assertEqual(d.cola, [2])
            self.assertEqual(d.fila["ordinal"], 2)
        finally:
            d.close()
            self.aplicacion.processEvents()

    def test_main_view_never_labels_an_old_async_image_as_the_new_frame(self):
        from bisagra_escritorio.previsualizacion import CACHE, color

        CACHE.clear()
        from bisagra_escritorio.aplicacion import Ventana

        iniciado = threading.Event()
        release = threading.Event()

        def delayed(raiz, fila, dimensiones, ancho):
            if fila["source"]["name"] == "00000.png":
                iniciado.set()
                release.wait(5)
            return color(raiz, fila, dimensiones, ancho)

        hardware = {
            "encoder": "libx264",
            "ffmpeg": None,
            "recommended_workers": 2,
            "logical_cpus": 2,
            "gpu": "test CPU",
        }
        with (
            patch.object(motor, "detectar_equipo", return_value=hardware),
            patch("bisagra_escritorio.previsualizacion.color", side_effect=delayed),
            patch.object(
                motor,
                "par_comparativo",
                side_effect=lambda g, fila, dimensiones: np.full(
                    (20, 40, 3), fila["ordinal"], np.uint8
                ),
            ),
        ):
            w = Ventana()
            w.show()
            deadline = time.monotonic() + 10
            while w.trabajador.isRunning():
                self.aplicacion.processEvents()
                QTest.qWait(10)
                self.assertLess(time.monotonic(), deadline)
            self.aplicacion.processEvents()
            w.mostrar_resultado(estabilizacion.abrir_estado(self.trabajo))
            self.assertTrue(iniciado.wait(2))
            w.seleccionar_ordinal(1)
            self.assertIsNone(w.imagen_previsualizacion)
            release.set()
            while w.imagen_previsualizacion is None or w._lector_fotogramas.isRunning():
                self.aplicacion.processEvents()
                QTest.qWait(10)
                self.assertLess(time.monotonic(), deadline)
            self.assertEqual(w.imagen_previsualizacion.pixelColor(0, 0).red(), 1)
            self.assertIn("00001.png", w.etiqueta_fotograma.text())
            self.assertIn("Aviso", w.etiqueta_fotograma.text())
            w.reloj_observacion.stop()
            w.close()
            self.aplicacion.processEvents()


if __name__ == "__main__":
    unittest.main()
