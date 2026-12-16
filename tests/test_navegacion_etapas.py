"""Navegación única y carga automática del fotograma definido en Fuente."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import faulthandler
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QPushButton, QTabWidget, QWidget

from bisagra_escritorio import motor
from bisagra_escritorio.aplicacion import Ventana
from bisagra_escritorio.interfaz import aplicar_estilo


class NavegacionEtapasTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        aplicar_estilo(cls.app)

    def esperar(self, condicion, timeout=10):
        limite = time.monotonic() + timeout
        while not condicion():
            self.app.processEvents()
            QTest.qWait(5)
            if time.monotonic() >= limite:
                w = self.ventana
                estado = {
                    "trabajador_activo": bool(w.trabajador and w.trabajador.isRunning()),
                    "resultado_completo": (w.resultado or {}).get("complete"),
                    "filas": len((w.resultado or {}).get("rows", [])),
                    "mensaje": w.estado.text(),
                }
                if w.trabajo_activo:
                    try:
                        estado["avance_guardado"] = json.loads(
                            (Path(w.trabajo_activo) / "analysis/progress.json").read_text(
                                encoding="utf-8"
                            )
                        )
                    except (OSError, ValueError) as error:
                        estado["avance_guardado"] = str(error)
                faulthandler.dump_traceback()
                self.fail(f"Se agotaron {timeout} s esperando: {estado}")
        self.app.processEvents()

    def setUp(self):
        self.temporal = tempfile.TemporaryDirectory()
        self.raiz = Path(self.temporal.name)
        for i, valor in enumerate([0, 16384, 65535]):
            cv2.imwrite(str(self.raiz / f"{i:04d}.png"), np.full((100, 160), valor, np.uint16))
        with patch.object(Ventana, "iniciar_tarea"):
            self.ventana = Ventana()
        self.ventana.show()
        self.ventana.fuente.setText(str(self.raiz))

    def tearDown(self):
        w = self.ventana
        w.cancelar_lectura_fuente()
        self.esperar(lambda: not w._lector_fuente or not w._lector_fuente.isRunning())
        self.esperar(lambda: not w.trabajador or not w.trabajador.isRunning(), timeout=30)
        w.close()
        self.app.processEvents()
        self.temporal.cleanup()

    def esperar_imagen(self):
        self.esperar(
            lambda: (
                self.ventana.imagen_referencia is not None
                and self.ventana._lector_fuente
                and not self.ventana._lector_fuente.isRunning()
            )
        )

    def test_unica_navegacion_superior_sin_numeros_ni_pestanas(self):
        w = self.ventana
        self.assertEqual(
            [b.text() for b in w.botones_vista.values()],
            ["Fuente", "Estabilización", "Revisión", "Exportar datos", "Exportar video"],
        )
        self.assertEqual(w.inicio.findChildren(QTabWidget), [])
        self.assertFalse(
            any(b.text().startswith("Ver fotograma") for b in w.findChildren(QPushButton))
        )
        opciones_fuente = w.opciones_etapa.widget(0).widget()
        opciones_estabilizacion = w.opciones_etapa.widget(1).widget()
        self.assertIs(w.formato.parentWidget(), opciones_fuente)
        for control in (w.fps, w.cadencias):
            self.assertIs(control.parentWidget(), opciones_estabilizacion)
        self.assertFalse(w.secuencia_completa.isVisible())
        self.assertFalse(w.start.isVisible())
        self.assertFalse(w.cantidad.isVisible())
        self.assertFalse(hasattr(w, "cadencia_sugerida"))
        self.assertFalse(hasattr(w, "ayuda_formato"))
        self.assertFalse(hasattr(w, "generar_comparacion"))
        self.assertIn("(Super 8)", w.cadencias.itemText(1))
        for clave, indice in [
            ("estabilizacion", 1),
            ("fuente", 0),
            ("estabilizacion", 1),
            ("fuente", 0),
        ]:
            QTest.mouseClick(w.botones_vista[clave], Qt.LeftButton)
            self.assertEqual(w.visores_etapa.currentIndex(), indice)
            self.assertEqual(w.opciones_etapa.currentIndex(), indice)
            self.assertTrue(w.botones_vista[clave].isChecked())

    def test_carga_numero_deslizador_y_archivo_actualizan_el_visor(self):
        w = self.ventana
        QTest.mouseClick(w.cargar_secuencia, Qt.LeftButton)
        self.esperar_imagen()
        self.assertEqual(w.indice_referencia.value(), 0)
        self.assertEqual(w.imagen_referencia.pixelColor(0, 0).red(), 0)
        w.indice_referencia.setFocus()
        w.indice_referencia.selectAll()
        QTest.keyClicks(w.indice_referencia, "2")
        QTest.keyClick(w.indice_referencia, Qt.Key_Return)
        self.esperar_imagen()
        self.assertEqual(w.imagen_referencia.pixelColor(0, 0).red(), 255)
        with patch.object(
            QFileDialog, "getOpenFileName", return_value=(str(self.raiz / "0001.png"), "")
        ):
            QTest.mouseClick(w.archivo_referencia, Qt.LeftButton)
        self.esperar_imagen()
        self.assertEqual(w.indice_referencia.value(), 1)
        self.assertGreater(w.imagen_referencia.pixelColor(0, 0).red(), 0)
        self.assertLess(w.imagen_referencia.pixelColor(0, 0).red(), 255)
        QTest.mouseClick(
            w.deslizador_referencia,
            Qt.LeftButton,
            pos=QPoint(4, w.deslizador_referencia.height() // 2),
        )
        self.esperar_imagen()
        self.assertEqual(w.indice_referencia.value(), 0)
        self.assertEqual(w.imagen_referencia.pixelColor(0, 0).red(), 0)
        salida = Path("results/revisiones_gui")
        salida.mkdir(exist_ok=True)
        w.grab().save(str(salida / "fuente.png"))
        QTest.mouseClick(w.botones_vista["estabilizacion"], Qt.LeftButton)
        self.app.processEvents()
        w.grab().save(str(salida / "estabilizacion.png"))
        self.assertFalse(w.imagen.pixmap().isNull())
        self.assertIn(
            "Define las referencias en Fuente · 0 de 3 fotogramas", w.avance_fotogramas.text()
        )
        referencia = w.imagen_referencia.cacheKey()
        w.seleccionar_ordinal(1)
        self.esperar(
            lambda: not w._lector_fuente.isRunning() and "índice 1" in w.etiqueta_fotograma.text()
        )
        self.assertEqual(w.imagen_referencia.cacheKey(), referencia)

    def test_cambio_durante_lectura_conserva_solo_la_ultima_seleccion(self):
        w = self.ventana
        iniciada = threading.Event()
        liberar = threading.Event()
        leer = motor.leer_verificado
        lecturas = []

        def lento(raiz, entrada, ancho=1200):
            lecturas.append(entrada["name"])
            if len(lecturas) == 1:
                iniciada.set()
                if not liberar.wait(5):
                    raise TimeoutError("Lectura sin liberar")
            return leer(raiz, entrada, ancho)

        with patch.object(motor, "leer_verificado", side_effect=lento):
            w.inventario_listo(motor.informacion_secuencia(self.raiz))
            self.esperar(iniciada.is_set)
            try:
                w.indice_referencia.setValue(2)
                w.indice_referencia.setValue(1)
                self.assertTrue(w.indice_referencia.isEnabled())
                self.assertIsNone(w.imagen_referencia)
                QTest.mouseClick(w.botones_vista["estabilizacion"], Qt.LeftButton)
            finally:
                liberar.set()
            self.esperar_imagen()
        self.assertEqual(lecturas, ["0000.png", "0001.png"])
        self.assertEqual(w.visores_etapa.currentIndex(), 1)
        self.assertEqual(w.indice_referencia.value(), 1)
        self.assertLess(w.imagen_referencia.pixelColor(0, 0).red(), 255)

    def test_marcadores_conservan_referencias_y_procesan_solo_el_tramo(self):
        import test_revision_estabilizacion as datos

        from bisagra_escritorio import estabilizacion

        w = self.ventana
        propuesta = datos.EstabilizacionTests().propuesta(self.raiz / "pelicula", 6)
        w.fuente.setText(propuesta["root"])
        w.mostrar_propuestas(propuesta)
        w.ir_estabilizacion()
        self.app.processEvents()
        self.assertFalse(w.imagen.pixmap().isNull())
        linea = w.linea_tiempo
        QTest.mousePress(linea, Qt.LeftButton, pos=QPoint(linea.width() - 2, 10))
        QTest.mouseMove(linea, QPoint(linea.posicion(1), 10))
        QTest.mouseRelease(linea, Qt.LeftButton, pos=QPoint(linea.posicion(1), 10))
        self.assertEqual((linea.inicio_tramo, linea.fin_tramo), (0, 1))
        self.assertIs(w.propuesta, propuesta)
        self.assertEqual(w.cantidad.value(), 2)
        self.assertFalse(w.secuencia_completa.isChecked())
        w.equipo = {"ffmpeg": None, "encoder": "libx264"}
        w.salida.setText(str(self.raiz / "salidas"))
        errores = []
        bloqueo = [False]
        escribir = estabilizacion._guardar_json_atomico

        def escritura_con_bloqueo(ruta, contenido):
            if Path(ruta).name == "progress.json" and not bloqueo[0]:
                bloqueo[0] = True
                raise PermissionError("Bloqueo temporal del lector")
            return escribir(ruta, contenido)

        with (
            patch.object(w, "mostrar_error", side_effect=errores.append),
            patch.object(
                estabilizacion, "_guardar_json_atomico", side_effect=escritura_con_bloqueo
            ),
        ):
            w.analizar()
            trabajador = w.trabajador
            # Observar la señal sin sustituir el método QObject que la recibe.
            avance = QSignalSpy(trabajador.fotograma)
            self.assertFalse(w.boton_analizar.isEnabled())
            self.assertEqual(w.boton_analizar.text(), "Empezar estabilización")
            self.assertFalse(w.estado.isVisible())
            self.assertFalse(w.recursos.isVisible())
            self.assertTrue(w.etiqueta_fotograma.isVisible())
            self.assertTrue(w.progreso.text().endswith("%"))
            self.assertEqual(w.boton_analizar.grab().toImage().pixelColor(4, 4).name(), "#eeede5")
            w.analizar()
            self.assertIs(w.trabajador, trabajador)
            # Esta prueba integra el motor y las escrituras reales: su plazo
            # no es el de una interacción inmediata de la interfaz.
            self.esperar(
                lambda: bool(errores) or bool(w.resultado and w.resultado.get("complete")),
                timeout=30,
            )
            self.esperar(lambda: not w.trabajador.isRunning(), timeout=30)
            self.assertTrue(w.boton_analizar.isEnabled())
            self.assertEqual(w.boton_analizar.text(), "Volver a estabilizar")
        self.assertEqual(errores, [])
        self.assertTrue(bloqueo[0])
        self.assertGreaterEqual(avance.count(), 1)
        self.assertEqual([r["ordinal"] for r in w.resultado["rows"]], [0, 1])
        self.assertEqual(
            w.resultado["spec"]["execution"]["reference_index"], propuesta["reference_index"]
        )
        self.assertFalse(w.resultado["spec"]["execution"]["preview_enabled"])
        self.assertFalse((Path(w.trabajo_activo) / "comparison.mp4").exists())
        self.esperar(lambda: not w._lector_fotogramas or not w._lector_fotogramas.isRunning())
        self.assertIn("Estabilización terminada · 2 de 2 fotogramas", w.avance_fotogramas.text())
        QTest.mousePress(linea, Qt.LeftButton, pos=QPoint(linea.posicion(0), 10))
        QTest.mouseMove(linea, QPoint(linea.posicion(1), 10))
        QTest.mouseRelease(linea, Qt.LeftButton, pos=QPoint(linea.posicion(1), 10))
        self.assertFalse(w._preparando)
        self.assertTrue(w.reproducir.isEnabled())
        self.assertIn("1 de 1 fotogramas", w.avance_fotogramas.text())
        QTest.mouseClick(w.reproducir, Qt.LeftButton)
        self.assertTrue(w._reloj_fotogramas.isActive())
        self.assertEqual(w.ordinal_elegido, 1)
        QTest.mouseClick(w.reproducir, Qt.LeftButton)
        self.assertFalse(w._reloj_fotogramas.isActive())
        self.esperar(lambda: not w._lector_fotogramas or not w._lector_fotogramas.isRunning())
        self.assertEqual([r["ordinal"] for r in w.resultado["rows"]], [0, 1])

    def test_actualizacion_visual_reutiliza_el_par_sin_leer_originales(self):
        w = self.ventana
        w.ir_estabilizacion()
        w.trabajo_activo = "trabajo"
        w._analizando = True
        w._preparando = False
        fila = {"ordinal": 2, "source": {"name": "0002.png"}, "status": "accepted"}
        with patch.object(
            motor, "leer_verificado", side_effect=AssertionError("La vista no debe leer originales")
        ):
            w.mostrar_avance_visual(
                {"job": "trabajo", "row": fila, "image": np.zeros((100, 200, 3), np.uint8)}
            )
        self.assertFalse(w.imagen.pixmap().isNull())
        self.assertIn("0002.png", w.etiqueta_fotograma.text())
        w._analizando = False

    def test_controles_compartidos_y_limpiar_conservan_la_etapa(self):
        w = self.ventana
        self.app.processEvents()
        for boton in (w.boton_analizar, w.boton_pausa, w.boton_reanudar, w.limpiar):
            self.assertIs(boton.parentWidget(), w.barra_estabilizacion)
            self.assertEqual(boton.isVisible(), boton not in (w.boton_pausa, w.boton_reanudar))
        self.assertIs(w.progreso.parentWidget(), w.barra_estabilizacion)
        self.assertGreaterEqual(w.limpiar.geometry().left() - w.progreso.geometry().right(), 32)
        self.assertIs(w.boton_adaptable.parentWidget(), w.ajustes_tecnicos.contenido)
        w.trabajo_activo = str(self.raiz)
        w.marcar_ocupado(False)
        pagina = QWidget()
        pagina.etapa = "datos"
        w.integrar_panel(pagina)
        self.app.processEvents()
        self.assertFalse(w.barra_estabilizacion.isVisible())
        self.assertFalse(w.boton_analizar.isVisible())
        self.assertFalse(w.progreso.isVisible())
        w.mostrar_inicio()
        self.app.processEvents()
        self.assertTrue(w.barra_estabilizacion.isVisible())
        self.assertTrue(w.boton_analizar.isVisible())
        QTest.mouseClick(w.limpiar, Qt.LeftButton)
        self.assertIs(w.espacio_trabajo.currentWidget(), w.inicio)
        self.assertTrue(w.progreso.isVisible())
        self.assertIsNone(w.trabajo_activo)
