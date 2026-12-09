"""Inicialización Qt repetida y resultados de consultas que llegan tarde."""

import copy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import test_revision_estabilizacion as fixtures
from PySide6.QtWidgets import QApplication

from bisagra_escritorio import estabilizacion, interfaz, motor
from bisagra_escritorio.aplicacion import Ventana


class CicloInterfazTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(["pruebas"])

    def test_aplicar_estilo_repetidamente_conserva_el_traductor_instalado(self):
        interfaz.aplicar_estilo(self.app)
        traductor = self.app.traduccion_qt
        fuente = self.app.font()
        with patch.object(
            interfaz, "QTranslator", side_effect=AssertionError("No recrear el traductor")
        ):
            interfaz.aplicar_estilo(self.app)
            interfaz.aplicar_estilo(self.app)
        self.assertIs(self.app.traduccion_qt, traductor)
        self.assertEqual(self.app.font(), fuente)

    def test_consulta_anterior_no_reemplaza_el_resultado_final(self):
        with tempfile.TemporaryDirectory() as temporal:
            raiz = Path(temporal)
            propuesta = fixtures.EstabilizacionTests().propuesta(raiz / "fuente", 4)
            trabajo = raiz / "trabajo"
            final = motor.ejecutar(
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
            anterior = copy.deepcopy(final)
            anterior["complete"] = False
            anterior["progress"].update(complete=False, state="running")
            with patch.object(Ventana, "iniciar_tarea"):
                ventana = Ventana()
            consulta = Mock()
            consulta.isRunning.return_value = False
            try:
                ventana.trabajo_activo = str(trabajo)
                ventana.resultado = anterior
                with patch("bisagra_escritorio.aplicacion.Trabajador", return_value=consulta):
                    ventana.consultar_progreso()
                recibir = consulta.terminada.connect.call_args.args[0]
                with patch.object(ventana, "seleccionar_ordinal"):
                    ventana.mostrar_resultado(final)
                recibir(anterior)
                self.assertTrue(
                    ventana.resultado is final, "Una consulta antigua sustituyó el resultado final"
                )
                self.assertTrue(ventana.resultado["complete"])
                self.assertFalse(ventana.reloj_observacion.isActive())
            finally:
                ventana._consulta = None
                ventana.close()
                self.app.processEvents()


if __name__ == "__main__":
    unittest.main()
