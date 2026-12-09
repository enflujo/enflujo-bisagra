"""Preparación de intensidad coherente entre vista, calibraci?n y análisis."""

import copy
import json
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

from bisagra.entrada_salida import leer_analisis
from bisagra.preparacion import preparar_imagen, validar_preparacion
from bisagra.proceso import cargar_calibracion
from bisagra_escritorio import estabilizacion, motor, proyecto
from bisagra_escritorio.dialogo_preparacion import DialogoPreparacion


class PreparacionImagenTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def esperar(self, condicion):
        limite = time.monotonic() + 10
        while not condicion():
            self.app.processEvents()
            QTest.qWait(5)
            self.assertLess(time.monotonic(), limite)
        self.app.processEvents()

    def fuente(self, raiz):
        raiz.mkdir()
        imagen = np.full((600, 800, 3), 10, np.uint8)
        cv2.rectangle(imagen, (60, 220), (140, 340), (245, 245, 245), -1)
        imagen[100:500, 300:700] = (20, 80, 160)
        for i in range(3):
            cv2.imwrite(str(raiz / f"{i:05d}.png"), imagen)
        return motor.informacion_secuencia(raiz)

    def test_desactivado_identico_y_parametros_invalidos_rechazados(self):
        imagen = np.random.default_rng(9).random((100, 140), dtype=np.float32)
        self.assertIs(preparar_imagen(imagen), imagen)
        self.assertIs(preparar_imagen(imagen, {"suavizado": 0, "contraste_local": 0}), imagen)
        for ajustes in [
            {"suavizado": -1},
            {"contraste_local": 4},
            {"contraste_local": float("nan")},
            {"suavizado": True},
            {"otro": 1},
            [],
        ]:
            with self.subTest(ajustes=ajustes), self.assertRaises(ValueError):
                validar_preparacion(ajustes)
        copia = imagen.copy()
        salida = preparar_imagen(imagen, {"suavizado": 0.7, "contraste_local": 1})
        np.testing.assert_array_equal(imagen, copia)
        self.assertEqual(salida.shape, imagen.shape)
        self.assertEqual(salida.dtype, np.float32)
        self.assertGreaterEqual(float(salida.min()), 0)
        self.assertLessEqual(float(salida.max()), 1)

    def test_previa_calibracion_y_trabajador_reciben_los_mismos_pixeles(self):
        with tempfile.TemporaryDirectory() as temporal:
            raiz = Path(temporal)
            secuencia = self.fuente(raiz / "fuente")
            ajustes = {"suavizado": 0.5, "contraste_local": 1}
            raw, _ = leer_analisis(raiz / "fuente" / "00001.png")
            esperada = preparar_imagen(raw, ajustes)
            propuesta = motor.detectar(
                secuencia["root"],
                0,
                3,
                "super8",
                1,
                lambda *a: None,
                threading.Event(),
                indice_referencia=1,
                preparacion=ajustes,
            )
            np.testing.assert_array_equal(propuesta["image"], esperada)
            motor.ejecutar(
                propuesta,
                [0],
                raiz / "trabajo",
                1,
                18,
                {"ffmpeg": None, "encoder": "libx264"},
                lambda *a: None,
                estabilizacion.Control(),
                crear_previsualizacion=False,
            )
            cal, perfil, ref, plantillas = cargar_calibracion(raiz / "trabajo" / "calibration")
            np.testing.assert_array_equal(ref, esperada)
            self.assertEqual(perfil["preparacion_imagen"], ajustes)
            capturas = []
            localizar = motor.localizar

            def observar(g, *args):
                capturas.append(g.copy())
                return localizar(g, *args)

            with patch.object(motor, "localizar", side_effect=observar):
                motor.analizar_fotograma(
                    (
                        secuencia["root"],
                        secuencia["files"][1],
                        1,
                        cal,
                        perfil,
                        ref,
                        plantillas,
                        threading.Event(),
                        False,
                    )
                )
            self.assertTrue(capturas)
            np.testing.assert_array_equal(capturas[0], esperada)
            spec = json.loads((raiz / "trabajo" / "analysis" / "run.json").read_text())
            self.assertEqual(spec["calibration"]["profile"]["preparacion_imagen"], ajustes)

    def test_dialogo_compara_actualiza_restablece_y_conserva_zoom(self):
        with tempfile.TemporaryDirectory() as temporal:
            secuencia = self.fuente(Path(temporal) / "fuente")
            entrada = secuencia["files"][0]
            dialogo = DialogoPreparacion(
                secuencia["root"], entrada, regiones=[[0.02, 0.2, 0.24, 0.7]]
            )
            dialogo.show()
            try:
                self.esperar(
                    lambda: dialogo.aplicar.isEnabled() and not dialogo.trabajador.isRunning()
                )
                np.testing.assert_array_equal(dialogo.preparada, dialogo.base)
                color = dialogo.original.imagen.pixelColor(400, 300)
                self.assertEqual((color.red(), color.green(), color.blue()), (160, 80, 20))
                dialogo.analisis.scale(2, 2)
                dialogo.analisis.ajustado = False
                zoom = dialogo.analisis.transform().m11()
                dialogo.suavizado.setValue(0.6)
                dialogo.contraste.setValue(1)
                self.esperar(lambda: not dialogo.reloj.isActive())
                np.testing.assert_array_equal(
                    dialogo.preparada, preparar_imagen(dialogo.base, dialogo.valores())
                )
                self.assertAlmostEqual(dialogo.analisis.transform().m11(), zoom)
                self.assertEqual(len(dialogo.analisis.regiones), 1)
                dialogo.vista.setCurrentIndex(1)
                self.esperar(lambda: not dialogo.reloj.isActive())
                self.assertIn("solo para inspección", dialogo.estado.text())
                dialogo.restablecer()
                self.esperar(lambda: not dialogo.reloj.isActive())
                np.testing.assert_array_equal(dialogo.preparada, dialogo.base)
                dialogo.vista.setCurrentIndex(0)
                self.esperar(lambda: not dialogo.reloj.isActive())
                dialogo.analisis.ajustar()
                # Esta captura permite revisar visualmente la nueva herramienta.
                carpeta = Path("results")
                carpeta.mkdir(exist_ok=True)
                dialogo.grab().save(str(carpeta / "preparacion_imagen.png"))
            finally:
                dialogo.reject()
                self.app.processEvents()

    def test_aplicar_invalida_referencias_y_cancelar_conserva_proyecto(self):
        from bisagra_escritorio.aplicacion import Ventana

        with tempfile.TemporaryDirectory() as temporal:
            raiz = Path(temporal)
            secuencia = self.fuente(raiz / "fuente")
            propuesta = motor.detectar(
                secuencia["root"],
                0,
                3,
                "super8",
                1,
                lambda *a: None,
                threading.Event(),
                indice_referencia=0,
            )
            with patch.object(Ventana, "iniciar_tarea"):
                ventana = Ventana()
                ventana.fuente.setText(secuencia["root"])
                ventana.secuencia = secuencia
                ventana.indice_referencia.setRange(0, 2)
                ventana.mostrar_propuestas(copy.deepcopy(propuesta))
                try:

                    def aplicar(dialogo):
                        self.esperar(
                            lambda: (
                                dialogo.aplicar.isEnabled() and not dialogo.trabajador.isRunning()
                            )
                        )
                        dialogo.suavizado.setValue(0.6)
                        return DialogoPreparacion.Accepted

                    with patch.object(DialogoPreparacion, "exec", aplicar):
                        ventana.preparar_imagen_motor()
                    self.assertIsNone(ventana.propuesta)
                    self.assertEqual(ventana.referencias.rowCount(), 0)
                    self.assertEqual(
                        ventana.preparacion_imagen, {"suavizado": 0.6, "contraste_local": 0}
                    )
                    self.assertIn("próxima detección", ventana.estado.text())
                    ruta = raiz / "proyecto.bisagra"
                    proyecto.guardar(ruta, ventana.configuracion())
                    self.assertEqual(
                        proyecto.cargar(ruta)["configuracion"]["preparacion_imagen"],
                        ventana.preparacion_imagen,
                    )

                    def cancelar(dialogo):
                        self.esperar(lambda: not dialogo.trabajador.isRunning())
                        return DialogoPreparacion.Rejected

                    with patch.object(DialogoPreparacion, "exec", cancelar):
                        ventana.preparar_imagen_motor()
                    self.assertEqual(ventana.preparacion_imagen["suavizado"], 0.6)
                    # Esperar las lecturas antes de destruir los diálogos simulados.
                    for dialogo in ventana.findChildren(DialogoPreparacion):
                        self.esperar(lambda: not dialogo.trabajador.isRunning())
                finally:
                    ventana.cancelar_lectura_fuente()
                    if ventana._lector_fuente:
                        self.esperar(lambda: not ventana._lector_fuente.isRunning())
                    ventana.close()
                    self.app.processEvents()


if __name__ == "__main__":
    unittest.main()
