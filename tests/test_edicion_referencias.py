"""Gestos del visor y validación de referencias dibujadas sobre la imagen."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import copy
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np
import test_revision_estabilizacion as datos_prueba
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel

from bisagra_escritorio import estabilizacion, motor
from bisagra_escritorio.aplicacion import Ventana
from bisagra_escritorio.fuente import VisorFuente


class EdicionReferencias(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.visor = VisorFuente()
        self.visor.resize(700, 500)
        self.visor.show()
        imagen = QImage(800, 600, QImage.Format_RGB888)
        imagen.fill(Qt.black)
        self.visor.mostrar(imagen)
        self.visor.editar(True)
        self.visor.establecer_regiones([[0.1, 0.2, 0.3, 0.5]])
        self.app.processEvents()

    def tearDown(self):
        self.visor.close()

    def punto(self, x, y):
        return self.visor.mapFromScene(QPointF(x, y))

    def arrastrar(self, inicio, fin, boton=Qt.LeftButton):
        QTest.mousePress(self.visor.viewport(), boton, pos=self.punto(*inicio))
        QTest.mouseMove(self.visor.viewport(), self.punto(*fin))
        QTest.mouseRelease(self.visor.viewport(), boton, pos=self.punto(*fin))

    def test_seleccionar_mover_flechas_borrar_y_limites(self):
        cambios = []
        borradas = []
        self.visor.region_modificada.connect(lambda i, r: cambios.append((i, r)))
        self.visor.referencia_borrada.connect(borradas.append)
        QTest.mouseClick(self.visor.viewport(), Qt.LeftButton, pos=self.punto(150, 200))
        self.assertEqual(self.visor.seleccion, 0)
        self.assertFalse(cambios)
        self.arrastrar((150, 200), (190, 220))
        self.assertAlmostEqual(cambios[-1][1][0], 0.15, delta=0.003)
        anterior = self.visor.regiones[0].left()
        QTest.keyClick(self.visor, Qt.Key_Right)
        self.assertEqual(self.visor.regiones[0].left(), anterior + 1)
        QTest.keyClick(self.visor, Qt.Key_Down, Qt.ShiftModifier)
        self.assertAlmostEqual(self.visor.regiones[0].height(), 180)
        self.arrastrar((190, 220), (-100, -100))
        self.assertEqual(self.visor.regiones[0].left(), 0)
        self.assertEqual(self.visor.regiones[0].top(), 0)
        QTest.keyClick(self.visor, Qt.Key_Delete)
        self.assertEqual(borradas, [0])

    def test_dibujar_redimensionar_y_conservar_zoom(self):
        nuevas = []
        cambios = []
        self.visor.region_elegida.connect(nuevas.append)
        self.visor.region_modificada.connect(lambda i, r: cambios.append(r))
        self.visor.scale(1.5, 1.5)
        self.visor.ajustado = False
        escala = self.visor.transform().m11()
        self.arrastrar((500, 400), (350, 250))
        self.assertEqual(len(nuevas), 1)
        self.assertAlmostEqual(nuevas[0][0], 350 / 800, delta=0.003)
        self.assertEqual(len(self.visor.regiones), 1)
        QTest.mouseClick(self.visor.viewport(), Qt.LeftButton, pos=self.punto(150, 200))
        self.arrastrar((240, 300), (270, 330))
        self.assertEqual(len(cambios), 1)
        self.assertAlmostEqual(cambios[0][2], 270 / 800, delta=0.003)
        self.assertEqual(self.visor.transform().m11(), escala)

    def test_panear_con_ambos_botones_sin_dibujar(self):
        nuevas = []
        self.visor.region_elegida.connect(nuevas.append)
        self.visor.scale(3, 3)
        self.visor.ajustado = False
        for boton in (Qt.MiddleButton, Qt.RightButton):
            barra = self.visor.horizontalScrollBar()
            barra.setValue((barra.maximum() + barra.minimum()) // 2)
            anterior = barra.value()
            self.arrastrar((400, 300), (430, 320), boton)
            self.assertNotEqual(barra.value(), anterior)
        self.assertFalse(nuevas)

    def test_cursores_coinciden_con_las_zonas_y_los_gestos(self):
        def cursor(x, y, esperado):
            QTest.mouseMove(self.visor.viewport(), self.punto(x, y))
            self.app.processEvents()
            self.assertEqual(self.visor.viewport().cursor().shape(), esperado)

        cursor(400, 350, Qt.CrossCursor)
        cursor(150, 200, Qt.SizeAllCursor)
        QTest.mouseClick(self.visor.viewport(), Qt.LeftButton, pos=self.punto(150, 200))
        for x, y, esperado in [
            (80, 120, Qt.SizeFDiagCursor),
            (240, 120, Qt.SizeBDiagCursor),
            (240, 300, Qt.SizeFDiagCursor),
            (80, 300, Qt.SizeBDiagCursor),
        ]:
            cursor(x, y, esperado)
            QTest.mousePress(self.visor.viewport(), Qt.LeftButton, pos=self.punto(x, y))
            self.assertEqual(self.visor.gesto[0], "esquina")
            self.assertEqual(self.visor.viewport().cursor().shape(), esperado)
            QTest.mouseRelease(self.visor.viewport(), Qt.LeftButton, pos=self.punto(x, y))
        QTest.mousePress(self.visor.viewport(), Qt.RightButton, pos=self.punto(400, 350))
        self.assertEqual(self.visor.viewport().cursor().shape(), Qt.ClosedHandCursor)
        QTest.mouseRelease(self.visor.viewport(), Qt.RightButton, pos=self.punto(400, 350))
        self.assertEqual(self.visor.viewport().cursor().shape(), Qt.CrossCursor)
        self.visor.editar(False)
        cursor(150, 200, Qt.ArrowCursor)

    def test_integracion_agregar_ajustar_borrar_sin_panel_inferior(self):
        with tempfile.TemporaryDirectory() as temporal, patch.object(Ventana, "iniciar_tarea"):
            propuesta = datos_prueba.EstabilizacionTests().propuesta(Path(temporal) / "fuente", 4)
            ventana = Ventana()
            ventana.mostrar_propuestas(propuesta)
            ventana.show()
            self.app.processEvents()
            try:
                self.assertTrue(ventana.referencias.isHidden())
                self.assertFalse(hasattr(ventana, "actualizar_region"))
                self.assertNotIn(
                    "SECUENCIA Y FOTOGRAMA DE REFERENCIA",
                    [w.text() for w in ventana.findChildren(QLabel)],
                )
                original = propuesta["proposals"][0]
                x, y, w, h = original["calibration"]["box"]
                rectangulo = ventana.visor_fuente.regiones[0]
                self.assertAlmostEqual(rectangulo.left(), x)
                self.assertAlmostEqual(rectangulo.top(), y)
                self.assertAlmostEqual(rectangulo.width(), w)
                self.assertAlmostEqual(rectangulo.height(), h)
                self.assertLess(
                    rectangulo.width(),
                    (original["anchor"]["roi"][2] - original["anchor"]["roi"][0]) * 800,
                )
                visible = ventana.region_visible(original)
                busqueda = list(original["anchor"]["roi"])
                nueva = [v + 0.01 for v in visible]
                ventana.ajustar_region(0, nueva)
                for valor, anterior in zip(original["anchor"]["roi"], busqueda):
                    self.assertAlmostEqual(valor, anterior + 0.01)
                ventana.agregar_region([0.5, 0.1, 0.8, 0.3])
                self.assertEqual(ventana.region_visible(original), nueva)
                self.assertEqual(len(ventana.propuesta["proposals"]), 2)
                ventana.ajustar_region(1, [0.4, 0.1, 0.7, 0.3])
                self.assertEqual(
                    ventana.propuesta["proposals"][1]["anchor"]["roi"], [0.4, 0.1, 0.7, 0.3]
                )
                ventana.borrar_region(0)
                self.assertEqual(ventana.referencias.rowCount(), 1)
                self.assertEqual(len(ventana.visor_fuente.regiones), 1)
                ventana.borrar_region(0)
                self.assertEqual(ventana.referencias.rowCount(), 0)
            finally:
                ventana.close()

    def test_referencia_manual_llega_a_calibracion_y_error_conserva_edicion(self):
        with tempfile.TemporaryDirectory() as temporal:
            raiz = Path(temporal)
            propuesta = datos_prueba.EstabilizacionTests().propuesta(raiz / "fuente", 4)
            roi = propuesta["proposals"][0]["anchor"]["roi"]
            propuesta["proposals"] = [
                {
                    "anchor": {
                        "id": "manual_test",
                        "kind": "perforation",
                        "roi": roi,
                        "search_halo": True,
                    },
                    "manual_pending": True,
                }
            ]
            validada = motor.validar_ediciones(propuesta, lambda *a: None, threading.Event())
            self.assertNotIn("manual_pending", validada["proposals"][0])
            estado = motor.ejecutar(
                validada,
                [0],
                raiz / "analisis",
                1,
                18,
                {"ffmpeg": None, "encoder": "libx264"},
                lambda *a: None,
                estabilizacion.Control(),
                crear_previsualizacion=False,
            )
            self.assertTrue(all(r["status"] == "accepted" for r in estado["rows"]))
            propuesta["proposals"][0]["anchor"]["roi"] = [0.5, 0.1, 0.8, 0.3]
            anterior = copy.deepcopy(propuesta["proposals"])
            with self.assertRaises(ValueError):
                motor.validar_ediciones(propuesta, lambda *a: None, threading.Event())
            self.assertEqual(propuesta["proposals"], anterior)

    def test_iniciar_estabilizacion_valida_y_continua_con_los_cambios(self):
        with tempfile.TemporaryDirectory() as temporal:
            raiz = Path(temporal)
            propuesta = datos_prueba.EstabilizacionTests().propuesta(raiz / "fuente", 4)
            with patch.object(Ventana, "iniciar_tarea"):
                ventana = Ventana()
            errores = []
            liberar_analisis = threading.Event()
            analizar_fotograma = motor.analizar_fotograma

            def esperar_avance(argumentos):
                if not liberar_analisis.wait(30):
                    raise TimeoutError("No se liberó el análisis de prueba")
                return analizar_fotograma(argumentos)

            try:
                ventana.fuente.setText(propuesta["root"])
                ventana.mostrar_propuestas(propuesta)
                visible = ventana.region_visible(propuesta["proposals"][0])
                ventana.ajustar_region(0, visible)
                ventana.equipo = {"ffmpeg": None, "encoder": "libx264"}
                ventana.salida.setText(str(raiz / "salida"))
                ventana.reloj_observacion.setInterval(20)
                with (
                    patch.object(ventana, "mostrar_error", side_effect=errores.append),
                    patch.object(
                        ventana, "mostrar_resultado", wraps=ventana.mostrar_resultado
                    ) as resultado_final,
                    patch.object(motor, "analizar_fotograma", new=esperar_avance),
                ):
                    ventana.analizar()
                    limite = time.monotonic() + 30
                    # Obliga a recibir un avance parcial antes de permitir que
                    # termine el motor, reproduciendo el orden visto en Intel.
                    while not ventana.resultado and not errores:
                        self.app.processEvents()
                        QTest.qWait(5)
                        self.assertLess(time.monotonic(), limite)
                    self.assertFalse(errores)
                    self.assertFalse(ventana.resultado["complete"])
                    resultado_final.assert_not_called()
                    liberar_analisis.set()
                    # isRunning() puede ser falso antes de que Qt entregue done
                    # al hilo de interfaz. Esperar también el callback final.
                    while not errores and (
                        not resultado_final.called
                        or (ventana.trabajador and ventana.trabajador.isRunning())
                    ):
                        self.app.processEvents()
                        QTest.qWait(5)
                        self.assertLess(time.monotonic(), limite)
                self.assertFalse(errores)
                resultado_final.assert_called_once()
                self.assertTrue(ventana.resultado["complete"])
                self.assertFalse(ventana.propuesta["proposals"][0].get("manual_pending"))
                self.assertEqual(ventana.region_visible(ventana.propuesta["proposals"][0]), visible)
            finally:
                liberar_analisis.set()
                if ventana.trabajador and ventana.trabajador.isRunning():
                    ventana.trabajador.cancelacion.set()
                    ventana.trabajador.wait()
                ventana.reloj_observacion.stop()
                self.app.processEvents()
                limite = time.monotonic() + 10
                while any(
                    w and w.isRunning()
                    for w in [ventana._consulta, ventana._lector_fotogramas, ventana._lector_fuente]
                ):
                    self.app.processEvents()
                    QTest.qWait(5)
                    self.assertLess(time.monotonic(), limite)
                ventana.close()
                self.app.processEvents()

    def test_nueva_referencia_se_suma_a_la_existente_con_ambas_polaridades(self):
        for polaridad in ("bright", "dark"):
            with self.subTest(polaridad=polaridad), tempfile.TemporaryDirectory() as temporal:
                raiz = Path(temporal)
                imagen = np.full((600, 800), 0.5, np.float32)
                cv2.rectangle(imagen, (60, 220), (140, 340), 0.95, -1)
                cv2.rectangle(
                    imagen, (660, 220), (740, 340), 0.95 if polaridad == "bright" else 0.05, -1
                )
                for i in range(4):
                    cv2.imwrite(str(raiz / f"{i:05d}.png"), np.uint16(imagen * 65535))
                propuesta = motor.detectar(
                    raiz, 0, 4, "super8", 1, lambda *a: None, threading.Event(), indice_referencia=2
                )
                existente = next(
                    p for p in propuesta["proposals"] if p["calibration"]["center"][0] < 400
                )
                propuesta["proposals"] = [
                    existente,
                    {
                        "anchor": {
                            "id": "manual_extra",
                            "kind": "perforation",
                            "roi": [0.77, 0.24, 0.99, 0.70],
                            "search_halo": True,
                        },
                        "manual_pending": True,
                    },
                ]
                validada = motor.validar_ediciones(propuesta, lambda *a: None, threading.Event())
                self.assertEqual(len(validada["proposals"]), 2)
                self.assertEqual(validada["proposals"][0]["anchor"], existente["anchor"])
                self.assertEqual(validada["proposals"][1]["anchor"]["polarity"], polaridad)
                self.assertGreaterEqual(validada["proposals"][1]["coverage"], 0.75)

    def test_dibujar_sin_deteccion_y_despues_de_un_fallo(self):
        with tempfile.TemporaryDirectory() as temporal, patch.object(Ventana, "iniciar_tarea"):
            base = datos_prueba.EstabilizacionTests().propuesta(Path(temporal) / "fuente", 4)
            ventana = Ventana()
            try:
                ventana.fuente.setText(base["root"])
                ventana.secuencia = {"root": base["root"], "files": base["files"]}
                ventana.mostrar_fotograma_fuente((base["image"], base["meta"]))
                self.assertIsNone(ventana.propuesta)
                self.assertTrue(ventana.visor_fuente.editando)
                # Al terminar una detección fallida también debe permitir dibujar.
                ventana.marcar_ocupado(True)
                self.assertFalse(ventana.visor_fuente.editando)
                ventana.marcar_ocupado(False)
                self.assertTrue(ventana.visor_fuente.editando)

                def ejecutar(fn, success):
                    success(fn(lambda *a: None, threading.Event()))

                with patch.object(ventana, "iniciar_tarea", side_effect=ejecutar):
                    ventana.agregar_region(base["proposals"][0]["anchor"]["roi"])
                self.assertEqual(len(ventana.propuesta["proposals"]), 1)
                self.assertTrue(ventana.propuesta["proposals"][0]["manual_pending"])
                validada = motor.validar_ediciones(
                    ventana.propuesta, lambda *a: None, threading.Event()
                )
                self.assertGreaterEqual(validada["proposals"][0]["coverage"], 0.75)
                ventana.borrar_region(0)
                ventana.agregar_region(base["proposals"][0]["anchor"]["roi"])
                self.assertEqual(len(ventana.propuesta["proposals"]), 1)
            finally:
                ventana.close()

    def test_16mm_perforaciones_sobre_soporte_claro(self):
        with tempfile.TemporaryDirectory() as temporal:
            raiz = Path(temporal)
            for i in range(4):
                imagen = np.full((900, 1200), 0.44, np.float32)
                imagen[:, 220:1000] = 0.12
                for x in (75, 1010):
                    for y in (150, 730):
                        cv2.rectangle(imagen, (x + i, y), (x + 140 + i, y + 95), 0.56, -1)
                cv2.imwrite(str(raiz / f"{i:05d}.png"), np.uint16(imagen * 65535))
            propuesta = motor.detectar(
                raiz, 0, 4, "16mm", 1, lambda *a: None, threading.Event(), indice_referencia=1
            )
            self.assertEqual(len(propuesta["proposals"]), 4)
            self.assertTrue(all(p["coverage"] == 1 for p in propuesta["proposals"]))
            centros = [p["calibration"]["center"][0] for p in propuesta["proposals"]]
            self.assertEqual(sum(x < 600 for x in centros), 2)
            self.assertEqual(sum(x > 600 for x in centros), 2)


if __name__ == "__main__":
    unittest.main()
