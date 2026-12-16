"""Regresiones de navegación, identidad y calibración para la publicación."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import copy
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import test_revision_estabilizacion as pruebas_estabilizacion
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from bisagra_escritorio import estabilizacion, motor, proyecto
from bisagra_escritorio.aplicacion import Ventana
from bisagra_escritorio.interfaz import aplicar_estilo


class PublicacionBisagra(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.aplicacion = QApplication.instance() or QApplication([])
        aplicar_estilo(cls.aplicacion)

    def esperar(self, condicion):
        limite = time.monotonic() + 10
        while not condicion():
            self.aplicacion.processEvents()
            QTest.qWait(5)
            self.assertLess(time.monotonic(), limite)
        self.aplicacion.processEvents()

    def test_lateral_sin_desplazamiento_horizontal_y_menu_separado(self):
        with patch.object(Ventana, "iniciar_tarea"):
            ventana = Ventana()
            ventana.resize(1024, 768)
            ventana.show()
            self.aplicacion.processEvents()
            try:
                ventana.fuente.setText("C:/" + "carpeta de originales/" * 30)
                for indice in (0, 1):
                    ventana.opciones_etapa.setCurrentIndex(indice)
                    self.aplicacion.processEvents()
                    zona = ventana.opciones_etapa.widget(indice)
                    self.assertEqual(zona.horizontalScrollBar().maximum(), 0)
                    self.assertLessEqual(zona.widget().width(), zona.viewport().width())
                self.assertLessEqual(ventana.width(), 1024)
                menus = [accion.text() for accion in ventana.menuBar().actions()]
                self.assertEqual(menus, ["Proyecto", "Ayuda"])
                proyecto = ventana.menuBar().actions()[0].menu()
                self.assertEqual(
                    [a.text() for a in proyecto.actions() if not a.isSeparator()],
                    [
                        "Nuevo",
                        "Abrir…",
                        "Guardar",
                        "Guardar como…",
                        "Abrir reciente",
                        "Reubicar originales…",
                        "Abrir análisis sin proyecto…",
                        "Almacenamiento y caché…",
                        "Preparar funciones de video…",
                    ],
                )
                self.assertIs(
                    ventana.boton_exportar_avance.parentWidget(),
                    ventana.opciones_etapa.widget(1).widget(),
                )
                self.assertFalse(ventana.boton_exportar_avance.isEnabled())
                self.assertFalse(ventana.botones_vista["revision"].isEnabled())
                self.assertIn("bisagra", ventana.windowTitle())
                self.assertFalse(ventana.windowIcon().isNull())
            finally:
                ventana.close()

    def test_ajuste_revalida_y_conserva_la_propuesta_si_falla(self):
        with tempfile.TemporaryDirectory() as temporal:
            propuesta = pruebas_estabilizacion.EstabilizacionTests().propuesta(
                Path(temporal) / "originales", 4
            )
            anterior = copy.deepcopy(propuesta["proposals"][0]["anchor"])
            ajustada = motor.revalidar_region(
                propuesta, 0, anterior["roi"], lambda *args: None, threading.Event()
            )
            self.assertGreaterEqual(ajustada["proposals"][0]["coverage"], 0.75)
            self.assertEqual(propuesta["proposals"][0]["anchor"], anterior)
            with self.assertRaises(ValueError):
                motor.revalidar_region(
                    propuesta, 0, [0.5, 0.1, 0.8, 0.3], lambda *args: None, threading.Event()
                )
            self.assertEqual(propuesta["proposals"][0]["anchor"], anterior)

    def test_referencias_guardadas_y_navegacion_desde_revision(self):
        with tempfile.TemporaryDirectory() as temporal:
            raiz = Path(temporal)
            propuesta = pruebas_estabilizacion.EstabilizacionTests().propuesta(
                raiz / "originales", 4
            )
            estado = motor.ejecutar(
                propuesta,
                [0],
                raiz / "analisis",
                1,
                18,
                {"ffmpeg": None, "encoder": "libx264"},
                lambda *args: None,
                estabilizacion.Control(),
                crear_previsualizacion=False,
            )
            with patch.object(Ventana, "iniciar_tarea"):
                ventana = Ventana()
                ventana.show()
                ventana.mostrar_resultado(estado)
                self.esperar(
                    lambda: (
                        ventana._lector_fotogramas and not ventana._lector_fotogramas.isRunning()
                    )
                )
                ventana.ir_fuente()
                self.esperar(lambda: not ventana._trabajador_referencias.isRunning())
                imagen = ventana.imagen_referencia.cacheKey()
                ventana.ir_estabilizacion()
                ventana.seleccionar_ordinal(estado["rows"][1]["ordinal"])
                self.esperar(lambda: not ventana._lector_fotogramas.isRunning())
                self.assertEqual(ventana.imagen_referencia.cacheKey(), imagen)
                ventana.revisar_fotograma()
                panel = ventana.espacio_trabajo.currentWidget()
                self.esperar(lambda: not panel.cargando and not panel.trabajador.isRunning())
                self.assertTrue(ventana.botones_vista["fuente"].isVisible())
                self.assertTrue(ventana.botones_vista["revision"].isChecked())
                QTest.mouseClick(ventana.botones_vista["fuente"], Qt.LeftButton)
                self.assertIs(ventana.espacio_trabajo.currentWidget(), ventana.inicio)
                self.assertEqual(ventana.visores_etapa.currentIndex(), 0)
                self.esperar(lambda: not ventana._trabajador_referencias.isRunning())
                ventana.reloj_observacion.stop()
                ventana.close()
                self.aplicacion.processEvents()

    def test_guardado_bisagra_y_lectura_sin_modificar_el_archivo(self):
        with tempfile.TemporaryDirectory() as temporal:
            raiz = Path(temporal)
            actual = raiz / "nuevo.bisagra"
            proyecto.guardar(actual, {"source": ""})
            contenido = actual.read_bytes()
            datos = proyecto.cargar(actual)
            self.assertEqual(datos["configuracion"]["source"], "")
            self.assertEqual(actual.read_bytes(), contenido)
            self.assertEqual(
                json.loads(actual.read_text(encoding="utf-8"))["aplicacion"], "bisagra"
            )

    def test_cadencia_salto_referencias_y_limpiar_seguimiento(self):
        from PySide6.QtCore import QPoint
        from PySide6.QtWidgets import QLabel

        with tempfile.TemporaryDirectory() as temporal:
            raiz = Path(temporal)
            propuesta = pruebas_estabilizacion.EstabilizacionTests().propuesta(
                raiz / "originales", 6
            )
            estado = motor.ejecutar(
                propuesta,
                [0],
                raiz / "analisis",
                1,
                18,
                {"ffmpeg": None, "encoder": "libx264"},
                lambda *a: None,
                estabilizacion.Control(),
                crear_previsualizacion=False,
            )
            with patch.object(Ventana, "iniciar_tarea"):
                ventana = Ventana()
                ventana.resize(1024, 768)
                ventana.show()
                try:
                    ventana.formato.setCurrentIndex(1)
                    self.assertEqual(ventana.fps.value(), 16)
                    ventana.formato.setCurrentIndex(3)
                    self.assertEqual(ventana.fps.value(), 24)
                    ventana.fps.setValue(20)
                    self.assertEqual(ventana.cadencias.currentIndex(), 5)
                    ventana.fuente.setText(propuesta["root"])
                    ventana.mostrar_propuestas(propuesta)
                    imagen = ventana.imagen_referencia.cacheKey()
                    ventana.referencias.item(0, 0).setCheckState(Qt.Unchecked)
                    for indice in (1, 0, 1, 0):
                        ventana.opciones_etapa.setCurrentIndex(indice)
                    self.assertIs(ventana.propuesta, propuesta)
                    self.assertEqual(ventana.imagen_referencia.cacheKey(), imagen)
                    self.assertEqual(ventana.referencias.item(0, 0).checkState(), Qt.Unchecked)
                    ventana.mostrar_resultado(estado)
                    self.esperar(
                        lambda: (
                            ventana._lector_fotogramas
                            and not ventana._lector_fotogramas.isRunning()
                        )
                    )
                    self.assertIs(ventana.propuesta, propuesta)
                    ventana.ir_estabilizacion()
                    self.aplicacion.processEvents()
                    QTest.mouseClick(
                        ventana.linea_tiempo,
                        Qt.LeftButton,
                        pos=QPoint(ventana.linea_tiempo.width() - 10, 30),
                    )
                    self.esperar(lambda: not ventana._lector_fotogramas.isRunning())
                    self.assertEqual(ventana.ordinal_elegido, 5)
                    ventana.reproducir.setFocus()
                    QTest.keyClick(ventana.reproducir, Qt.Key_Left)
                    self.esperar(lambda: not ventana._lector_fotogramas.isRunning())
                    self.assertEqual(ventana.ordinal_elegido, 4)
                    ventana.alternar_reproduccion()
                    self.assertEqual(ventana.reproducir.accessibleName(), "Pausar")
                    self.assertTrue(ventana.reproducir.property("activo"))
                    ventana.pausar_reproduccion()
                    self.assertEqual(ventana.reproducir.accessibleName(), "Reproducir")
                    self.assertFalse(ventana.reproducir.property("activo"))
                    ventana.limpiar_estabilizacion()
                    self.assertIs(ventana.espacio_trabajo.currentWidget(), ventana.inicio)
                    self.assertEqual(ventana.visores_etapa.currentIndex(), 1)
                    self.assertEqual(ventana.opciones_etapa.currentIndex(), 1)
                    self.assertTrue(ventana.botones_vista["estabilizacion"].isChecked())
                    self.assertIsNone(ventana.resultado)
                    self.assertIs(ventana.propuesta, propuesta)
                    self.assertTrue((raiz / "analisis" / "analysis" / "run.json").exists())
                    ventana.opciones_etapa.setCurrentIndex(0)
                    self.aplicacion.processEvents()
                    for etiqueta in ventana.opciones_etapa.widget(0).findChildren(QLabel):
                        if etiqueta.isVisible():
                            self.assertGreaterEqual(
                                etiqueta.height(), etiqueta.heightForWidth(etiqueta.width())
                            )
                    salida = Path("results/revisiones_gui")
                    salida.mkdir(exist_ok=True)
                    ventana.grab().save(str(salida / "fuente.png"))
                finally:
                    self.esperar(
                        lambda: (
                            not ventana._lector_fotogramas
                            or not ventana._lector_fotogramas.isRunning()
                        )
                    )
                    ventana.close()
                    self.aplicacion.processEvents()

    def test_rotulos_comparativos_fuera_de_la_imagen(self):
        import numpy as np

        imagen = np.ones((120, 240), np.float32)
        par = motor.par_comparativo(
            imagen, {"status": "review", "source": {"name": "prueba"}}, imagen.shape
        )
        self.assertEqual(par.shape, (396, 1440, 3))
        self.assertTrue(np.all(par[36:] == 255))

    def test_nueva_fuente_no_recupera_la_imagen_del_analisis_anterior(self):
        import cv2
        import numpy as np

        with tempfile.TemporaryDirectory() as temporal:
            raiz = Path(temporal)
            propuesta = pruebas_estabilizacion.EstabilizacionTests().propuesta(raiz / "anterior", 4)
            estado = motor.ejecutar(
                propuesta,
                [0],
                raiz / "analisis",
                1,
                18,
                {"ffmpeg": None, "encoder": "libx264"},
                lambda *a: None,
                estabilizacion.Control(),
                crear_previsualizacion=False,
            )
            nueva = raiz / "nueva"
            nueva.mkdir()
            cv2.imwrite(str(nueva / "00000.png"), np.full((80, 160), 65535, np.uint16))
            with patch.object(Ventana, "iniciar_tarea"):
                ventana = Ventana()
                ventana.show()
                ventana.mostrar_resultado(estado)
                try:
                    self.esperar(
                        lambda: (
                            ventana._lector_fotogramas
                            and not ventana._lector_fotogramas.isRunning()
                        )
                    )
                    ventana.ir_fuente()
                    self.esperar(lambda: not ventana._trabajador_referencias.isRunning())
                    self.assertIsNotNone(ventana.imagen_referencia)
                    # A saved-calibration read can still be in flight while the
                    # user chooses a different folder and displays its original.
                    from bisagra.proceso import cargar_calibracion

                    iniciada = threading.Event()
                    liberar = threading.Event()

                    def leer_tarde(*args):
                        iniciada.set()
                        if not liberar.wait(5):
                            raise TimeoutError("La prueba no liberó la lectura.")
                        return cargar_calibracion(*args)

                    ventana.imagen_referencia = None
                    with patch("bisagra.proceso.cargar_calibracion", side_effect=leer_tarde):
                        ventana.ir_fuente()
                        self.esperar(iniciada.is_set)
                        try:
                            ventana.fuente.setText(str(nueva))
                            ventana.inventario_listo(motor.informacion_secuencia(nueva))
                            self.esperar(
                                lambda: (
                                    ventana.imagen_referencia is not None
                                    and ventana._lector_fuente
                                    and not ventana._lector_fuente.isRunning()
                                )
                            )
                        finally:
                            liberar.set()
                            self.esperar(lambda: not ventana._trabajador_referencias.isRunning())
                    self.assertEqual(ventana.imagen_referencia.width(), 160)
                    self.assertEqual(ventana.referencias.rowCount(), 0)
                    # Already showing a clean original must also prevent a saved
                    # calibration from replacing it when revisiting the same source.
                    ventana.fuente.setText(propuesta["root"])
                    ventana.inventario_listo(motor.informacion_secuencia(propuesta["root"]))
                    self.esperar(
                        lambda: (
                            ventana.imagen_referencia is not None
                            and ventana._lector_fuente
                            and not ventana._lector_fuente.isRunning()
                        )
                    )
                    misma = ventana.imagen_referencia.cacheKey()
                    ventana.ir_estabilizacion()
                    ventana.ir_fuente()
                    self.aplicacion.processEvents()
                    self.assertEqual(ventana.imagen_referencia.cacheKey(), misma)
                    ventana.fuente.setText(str(nueva))
                    self.assertIsNone(ventana.secuencia)
                    self.assertIsNone(ventana.imagen_referencia)
                    ventana.inventario_listo(motor.informacion_secuencia(nueva))
                    self.esperar(
                        lambda: (
                            ventana.imagen_referencia is not None
                            and ventana._lector_fuente
                            and not ventana._lector_fuente.isRunning()
                        )
                    )
                    for _ in range(3):
                        ventana.ir_estabilizacion()
                        ventana.ir_fuente()
                        self.aplicacion.processEvents()
                    self.assertEqual(ventana.imagen_referencia.width(), 160)
                    self.assertEqual(ventana.imagen_referencia.height(), 80)
                    self.assertEqual(ventana.imagen_referencia.pixelColor(0, 0).red(), 255)
                    self.assertEqual(ventana.referencias.rowCount(), 0)
                    self.assertEqual(ventana.trabajo_activo, estado["job"])
                finally:
                    ventana.close()
                    self.aplicacion.processEvents()

    def test_inventario_anterior_no_sobrescribe_la_nueva_fuente(self):
        with patch.object(Ventana, "iniciar_tarea"):
            ventana = Ventana()
            ventana.show()
            try:
                ventana.fuente.setText("C:/nueva")
                ventana.inventario_listo(
                    {"root": str(Path("C:/anterior").resolve()), "files": [{"name": "0000.png"}]}
                )
                self.assertIsNone(ventana.secuencia)
                self.assertIsNone(ventana.imagen_referencia)
            finally:
                ventana.close()
                self.aplicacion.processEvents()


if __name__ == "__main__":
    unittest.main()
