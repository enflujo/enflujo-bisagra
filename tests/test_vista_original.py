"""El aspecto del visor no interviene en las medidas físicas."""

import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from bisagra.entrada_salida import inventario
from bisagra_escritorio import estabilizacion, motor, previsualizacion
from bisagra_escritorio.dialogo_revision import DialogoRevision


class VistaOriginalTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.raiz = Path(self.tmp.name)
        previsualizacion.CACHE.clear()

    def tearDown(self):
        previsualizacion.CACHE.clear()
        self.tmp.cleanup()

    def test_color_codificado_y_grises_sin_gamma_adicional(self):
        for extension, dtype in [("png", np.uint8), ("tiff", np.uint16)]:
            for gris in (False, True):
                with self.subTest(extension=extension, gris=gris):
                    imagen = np.full((81, 123, 3), (24, 87, 192), np.uint8)
                    if gris:
                        imagen = imagen[:, :, 1]
                    if dtype == np.uint16:
                        imagen = imagen.astype(dtype) * 257
                    ruta = self.raiz / f"original.{extension}"
                    cv2.imwrite(str(ruta), imagen)
                    entrada = next(e for e in inventario(self.raiz) if e["name"] == ruta.name)
                    pic, meta = previsualizacion.vista_original(
                        self.raiz, entrada, 1200, motor.leer_verificado
                    )
                    esperado = imagen if dtype == np.uint8 else np.uint8(imagen // 257)
                    if gris:
                        esperado = cv2.cvtColor(esperado, cv2.COLOR_GRAY2BGR)
                    np.testing.assert_array_equal(pic, esperado)
                    self.assertEqual(list(pic.shape[:2]), meta["analysis_shape"])
                    self.assertEqual(cv2.imread(str(ruta), cv2.IMREAD_UNCHANGED).dtype, dtype)

    def test_misma_matriz_sobre_color_y_rechazo_sin_correccion(self):
        imagen = np.zeros((80, 120, 3), np.uint8)
        imagen[20:60, 30:90] = (15, 90, 220)
        cv2.imwrite(str(self.raiz / "original.png"), imagen)
        entrada = inventario(self.raiz)[0]
        _, meta = motor.leer_verificado(self.raiz, entrada)
        matriz = np.eye(3)
        matriz[:2, 2] = [4, -3]
        fila = {
            "source": entrada,
            "metadata": meta,
            "status": "accepted",
            "matrix": matriz.tolist(),
        }
        for estado in ("accepted", "review"):
            fila["status"] = estado
            # Rendering measured frames must not read the analysis again.
            with patch.object(
                motor, "leer_verificado", side_effect=AssertionError("Solo imagen original")
            ):
                par = previsualizacion.par_original(self.raiz, fila, imagen.shape[:2])
            esperado = (
                cv2.warpAffine(imagen, matriz[:2], (120, 80), flags=cv2.INTER_LANCZOS4)
                if estado == "accepted"
                else imagen
            )
            np.testing.assert_array_equal(par[36:, :720], cv2.resize(imagen, (720, 480)))
            np.testing.assert_array_equal(par[36:, 720:], cv2.resize(esperado, (720, 480)))

    def test_cache_no_oculta_original_modificado(self):
        cv2.imwrite(str(self.raiz / "original.png"), np.full((50, 80, 3), 100, np.uint8))
        entrada = inventario(self.raiz)[0]
        previsualizacion.vista_original(self.raiz, entrada, 1200, motor.leer_verificado)
        with (self.raiz / "original.png").open("ab") as archivo:
            archivo.write(b"cambio")
        with self.assertRaisesRegex(ValueError, "cambió"):
            previsualizacion.vista_original(self.raiz, entrada, 1200, motor.leer_verificado)

    def test_dng_conserva_geometria_de_analisis_redondeada(self):
        entrada = {"name": "original.dng", "size": 1, "mtime_ns": 1}
        g = np.zeros((81, 121), np.float32)
        meta = {"original_shape": [163, 243], "analysis_shape": [81, 121]}
        pic = np.full((82, 121, 3), (20, 90, 180), np.uint8)
        with (
            patch.object(previsualizacion, "analisis_reducido", return_value=(g, meta)),
            patch.object(previsualizacion, "color", return_value=pic),
        ):
            vista, _ = previsualizacion.vista_original(
                self.raiz, entrada, 121, motor.leer_verificado
            )
        self.assertEqual(vista.shape, (81, 121, 3))
        np.testing.assert_array_equal(vista[40, 60], pic[40, 60])

    def test_color_en_deteccion_analisis_y_revision_sin_cambiar_matrices(self):
        imagen = np.full((600, 800, 3), 10, np.uint8)
        cv2.rectangle(imagen, (60, 220), (140, 340), (245, 245, 245), -1)
        imagen[100:500, 300:700] = (20, 80, 160)
        for i in range(3):
            cv2.imwrite(str(self.raiz / f"{i:05d}.png"), imagen)
        propuesta = motor.detectar(
            self.raiz, 0, 3, "super8", 1, lambda *a: None, threading.Event(), indice_referencia=1
        )
        self.assertEqual(propuesta["image"].ndim, 2)
        np.testing.assert_array_equal(propuesta["display_image"][300, 400], imagen[300, 400])
        # El destino debe estar fuera de los originales.
        with tempfile.TemporaryDirectory() as temporal:
            salida = Path(temporal) / "analisis"
            motor.ejecutar(
                propuesta,
                [0],
                salida,
                1,
                18,
                {"ffmpeg": None, "encoder": "libx264"},
                lambda *a: None,
                estabilizacion.Control(),
                crear_previsualizacion=False,
            )
            from bisagra.proceso import cargar_calibracion

            cal, perfil, ref, plantillas = cargar_calibracion(salida / "calibration")
            argumentos = (
                str(self.raiz),
                propuesta["files"][0],
                0,
                cal,
                perfil,
                ref,
                plantillas,
                threading.Event(),
            )
            sin, _ = motor.analizar_fotograma((*argumentos, False))
            con, par = motor.analizar_fotograma((*argumentos, True))
            self.assertEqual(con["status"], "accepted")
            self.assertEqual(sin["matrix"], con["matrix"])
            self.assertGreater(int(par[300, 400, 2]), int(par[300, 400, 0]))
            app = QApplication.instance() or QApplication([])
            dialogo = DialogoRevision(str(salida), 0)
            limite = time.monotonic() + 10
            try:
                while dialogo.cargando or dialogo.trabajador.isRunning():
                    app.processEvents()
                    QTest.qWait(5)
                    self.assertLess(time.monotonic(), limite)
                color = dialogo.antes.imagen_qt.pixelColor(400, 300)
                self.assertEqual((color.blue(), color.green(), color.red()), (20, 80, 160))
                self.assertIsNotNone(dialogo.despues.superposicion)
            finally:
                dialogo.close()
                app.processEvents()


if __name__ == "__main__":
    unittest.main()
