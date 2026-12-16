"""Continuidad de búsqueda, cursor preciso y cancelación de reanudaciones."""

import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PySide6.QtCore import QPoint, Qt
from PySide6.QtMultimedia import QMediaPlayer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from bisagra_escritorio.aplicacion import Ventana
from bisagra_escritorio.interfaz import aplicar_estilo


class ReproduccionUITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        aplicar_estilo(cls.app)

    def esperar_lectura(self):
        limite = time.monotonic() + 5
        while self.w._lector_fotogramas and self.w._lector_fotogramas.isRunning():
            self.app.processEvents()
            QTest.qWait(5)
            self.assertLess(time.monotonic(), limite)
        self.app.processEvents()

    def setUp(self):
        self.temporal = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporal.cleanup)
        for objetivo, kwargs in [
            ("bisagra_escritorio.aplicacion.Ventana.iniciar_tarea", {}),
            ("bisagra_escritorio.exportacion.ruta_verificada", {}),
            (
                "bisagra_escritorio.previsualizacion.par_guardado",
                {"return_value": np.zeros((10, 20, 3), np.uint8)},
            ),
        ]:
            parche = patch(objetivo, **kwargs)
            parche.start()
            self.addCleanup(parche.stop)
        self.w = Ventana()
        w = self.w
        w._preparando = False
        w.trabajo_activo = self.temporal.name
        filas = [dict(ordinal=i, source={"name": f"{i}.png"}, status="accepted") for i in (0, 2, 4)]
        w.resultado = dict(
            rows=filas,
            fps=24,
            complete=True,
            preview_available=False,
            spec={
                "source_root": self.temporal.name,
                "calibration": {"reference_meta": {"analysis_shape": [10, 10]}},
            },
        )
        w._indice_filas = {r["ordinal"]: i for i, r in enumerate(filas)}
        w.start.setValue(0)
        w.cantidad.setValue(5)
        w.fps.setValue(1)
        w.deslizador.setRange(0, 2)
        w.linea_tiempo.establecer_filas(0, 5, filas)
        w.linea_tiempo.establecer_tramo(0, 4, False)
        w.espacio_trabajo.setCurrentWidget(w.inicio)
        w.visores_etapa.setCurrentIndex(1)
        w.opciones_etapa.setCurrentIndex(1)
        w.resize(1024, 768)
        w.show()
        w.marcar_ocupado(False)
        w.seleccionar_ordinal(0)
        self.esperar_lectura()

    def tearDown(self):
        self.w.pausar_reproduccion()
        self.esperar_lectura()
        self.w.close()
        self.app.processEvents()

    def test_salto_con_reloj_continua_y_en_pausa_permanece_pausado(self):
        w = self.w
        w.alternar_reproduccion()
        w.buscar_fotograma(1)
        self.esperar_lectura()
        self.assertEqual(w.ordinal_elegido, 2)
        self.assertTrue(w._reloj_fotogramas.isActive())
        w.pausar_reproduccion()
        w.buscar_fotograma(2)
        self.esperar_lectura()
        self.assertEqual(w.ordinal_elegido, 4)
        self.assertFalse(w._reloj_fotogramas.isActive())

    def test_arrastre_suspende_avance_y_reanuda_al_soltar(self):
        w = self.w
        w.alternar_reproduccion()
        linea = w.linea_tiempo
        QTest.mousePress(linea, Qt.LeftButton, pos=QPoint(linea.posicion(2), 30))
        self.assertFalse(w._reloj_fotogramas.isActive())
        self.assertTrue(w.reproducir.property("activo"))
        QTest.mouseMove(linea, QPoint(linea.posicion(4), 30))
        QTest.mouseRelease(linea, Qt.LeftButton, pos=QPoint(linea.posicion(4), 30))
        self.esperar_lectura()
        self.assertEqual(w.ordinal_elegido, 4)
        self.assertTrue(w._reloj_fotogramas.isActive())

    def test_pausa_explicita_durante_busqueda_cancela_reanudacion(self):
        w = self.w
        w.alternar_reproduccion()
        w.iniciar_busqueda()
        w.buscar_ordinal(2)
        w.alternar_reproduccion()
        w.terminar_busqueda()
        self.esperar_lectura()
        self.assertFalse(w.reproduccion_activa())

    def test_mp4_busca_sin_cambiar_de_visor_ni_pausar(self):
        w = self.w
        w.resultado["preview_available"] = True
        w.visor.setCurrentIndex(1)
        with (
            patch.object(w.reproductor, "playbackState", return_value=QMediaPlayer.PlayingState),
            patch.object(w.reproductor, "setPosition") as posicion,
            patch.object(w.reproductor, "pause") as pausa,
        ):
            w.buscar_ordinal(2)
            posicion.assert_called_once_with(round(1000 / 24))
            pausa.assert_not_called()
            self.assertEqual(w.visor.currentIndex(), 1)
            self.assertEqual(w.ordinal_elegido, 2)

    def test_mp4_pausado_y_arrastre_no_arrancan_solos(self):
        w = self.w
        w.resultado["preview_available"] = True
        w.visor.setCurrentIndex(1)
        with (
            patch.object(w.reproductor, "playbackState", return_value=QMediaPlayer.PausedState),
            patch.object(w.reproductor, "play") as play,
            patch.object(w.reproductor, "setPosition") as posicion,
        ):
            w.iniciar_busqueda()
            w.buscar_ordinal(4)
            w.actualizar_posicion(0)  # Una notificación del destino anterior durante el arrastre.
            self.assertEqual(w.ordinal_elegido, 4)
            w.terminar_busqueda()
            posicion.assert_called_once_with(round(2000 / 24))
            play.assert_not_called()
            self.assertEqual(w.visor.currentIndex(), 1)

    def test_salto_a_excluido_en_reproduccion_elige_siguiente_incluido(self):
        w = self.w
        w.resultado["rows"] = [dict(r) for r in w.resultado["rows"]]
        w.resultado["rows"][1]["review_decision"] = {"action": "exclude"}
        w.alternar_reproduccion()
        w.buscar_ordinal(2)
        self.esperar_lectura()
        self.assertEqual(w.ordinal_elegido, 4)
        self.assertEqual(w.ordinales_reproduccion(), (0, 4))
        w.avanzar_fotogramas(-1)
        self.esperar_lectura()
        self.assertFalse(w.reproduccion_activa())
        self.assertEqual(w.ordinal_elegido, 2)  # La inspección sí puede ver el excluido.

    def test_destino_sin_medir_no_conserva_imagen_anterior(self):
        self.w.buscar_ordinal(1)
        self.assertIsNone(self.w.imagen_previsualizacion)
        self.assertIn("todavía no medido", self.w.imagen.text())
        self.assertEqual(self.w.ordinal_elegido, 1)

    def test_prioridad_de_columna_no_desplaza_destino_temporal(self):
        linea = self.w.linea_tiempo
        linea.establecer_filas(0, 10000, [{"ordinal": 2501, "status": "review"}])
        linea.resize(100, 90)
        linea._columns = {25: ("review", 2501)}
        self.assertEqual(linea.objetivo(25), 2500)

    def test_tramo_de_un_cuadro_se_puede_ampliar_con_el_asa_final(self):
        linea = self.w.linea_tiempo
        linea.establecer_tramo(2, 2, True)
        QTest.mousePress(linea, Qt.LeftButton, pos=QPoint(linea.posicion(2), 10))
        QTest.mouseMove(linea, QPoint(linea.posicion(4), 10))
        QTest.mouseRelease(linea, Qt.LeftButton, pos=QPoint(linea.posicion(4), 10))
        self.assertEqual((linea.inicio_tramo, linea.fin_tramo), (2, 4))

    def test_estado_completo_y_paneles_secundarios(self):
        w = self.w
        self.assertIn("Estabilización terminada", w.avance_fotogramas.text())
        self.assertFalse(w.progreso.isVisible())
        self.assertFalse(w.boton_pausa.isVisible())
        self.assertFalse(w.boton_reanudar.isVisible())
        self.assertFalse(w.boton_analizar.property("principal"))
        self.assertTrue(w.boton_analizar.property("secundario"))
        self.assertFalse(w.boton_adaptable.isVisible())
        self.assertFalse(w.deslizador.isVisible())
        self.assertTrue(w.linea_tiempo.isVisible())
        self.assertTrue(w.etiqueta_fotograma.isVisible())
        self.assertFalse(w.reproducir.icon().isNull())
        self.assertEqual(w.reproducir.text(), "")
        salida = Path("results/revisiones_gui")
        salida.mkdir(parents=True, exist_ok=True)
        w.grab().save(str(salida / "ux_estabilizacion.png"))


if __name__ == "__main__":
    unittest.main()
