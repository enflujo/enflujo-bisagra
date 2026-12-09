"""Avance fraccionario sin retrocesos ni porcentajes inventados."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import unittest

from PySide6.QtWidgets import QApplication

from bisagra_escritorio.progreso import Progreso


class ProgresoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_avanza_suavemente_solo_hasta_el_porcentaje_confirmado(self):
        barra = Progreso()
        barra.establecer(0.5)
        barra.animacion.setCurrentTime(110)
        self.assertGreater(barra.value(), 0)
        self.assertLess(barra.value(), 50)
        barra.animacion.setCurrentTime(220)
        self.assertEqual(barra.value(), 50)
        self.assertEqual(barra.text(), "0.5%")
        barra.animacion.setCurrentTime(1000)
        self.assertEqual(barra.value(), 50)

    def test_una_lectura_antigua_no_hace_retroceder_y_otra_tarea_reinicia(self):
        barra = Progreso()
        barra.establecer(40)
        barra.animacion.setCurrentTime(220)
        barra.establecer(32)
        self.assertEqual(barra.value(), 4000)
        self.assertEqual(barra.objetivo, 40)
        barra.establecer(100)
        barra.animacion.setCurrentTime(220)
        self.assertEqual(barra.text(), "100.0%")
        barra.reiniciar()
        self.assertEqual(barra.value(), 0)
        self.assertEqual(barra.text(), "0.0%")
        barra.establecer(2)
        barra.animacion.setCurrentTime(220)
        self.assertEqual(barra.text(), "2.0%")
