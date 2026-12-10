"""Zonas físicas explícitas y selección local sin fabricar soporte."""

import copy
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np
from PySide6.QtWidgets import QApplication

from bisagra.proceso import cargar_calibracion
from bisagra_escritorio import estabilizacion, motor
from bisagra_escritorio.aplicacion import Ventana


class PreparacionReferenciasTests(unittest.TestCase):
    def imagen(self):
        g = np.full((600, 800), 0.08, np.float32)
        g[110:185, 260:320] = 0.94
        g[390:465, 260:320] = 0.94
        return g

    def secuencia(self, root, danada=None):
        root.mkdir()
        for i in range(10):
            g = self.imagen() if i != danada else np.full((600, 800), 0.08, np.float32)
            cv2.imwrite(str(root / f"{i:05d}.png"), np.uint16(g * 65535))

    def test_zona_declarada_admite_perforaciones_interiores_sin_abrir_la_escena(self):
        g = self.imagen()
        self.assertEqual(motor.candidatas(g, "super8"), [])
        propuestas = motor.candidatas(g, "super8", [[0.28, 0.10, 0.43, 0.85]])
        self.assertEqual(len(propuestas), 2)
        for a, _, _ in propuestas:
            self.assertEqual(a["physical_search_zone"], [0.28, 0.10, 0.43, 0.85])
            self.assertNotIn("search_roi", a)
        self.assertEqual(motor.candidatas(g, "super8", [[0.6, 0.1, 0.9, 0.9]]), [])

    def test_recuadro_ajustado_conserva_las_dos_perforaciones_del_automatico(self):
        g = np.full((600, 800), 0.08, np.float32)
        g[110:185, 70:130] = 0.94
        g[390:465, 70:130] = 0.94
        zonas = [[65 / 800, 105 / 600, 135 / 800, 190 / 600], [0, 0.55, 0.25, 0.9]]
        automaticas = motor.candidatas(g, "custom")
        acotadas = motor.candidatas(g, "custom", zonas)
        self.assertEqual(len(automaticas), 2)
        self.assertEqual(len(acotadas), 2)
        for (a, ca, ta), (b, cb, tb) in zip(automaticas, acotadas):
            self.assertEqual(a["roi"], b["roi"])
            self.assertEqual(ca["box"], cb["box"])
            np.testing.assert_array_equal(ta, tb)
            # La selección espacial no cambia el seguimiento ni su recuperación.
            movida = cv2.warpAffine(g, np.float32([[1, 0, 0], [0, 1, 75]]), (800, 600))
            ajustes = {**motor.PREDETERMINADOS, "model": "physical-auto"}
            oa = motor.localizar(movida, ta, ca, ajustes)
            ob = motor.localizar(movida, tb, cb, ajustes)
            self.assertTrue(oa["valid"])
            self.assertTrue(ob["valid"])
            np.testing.assert_allclose(oa["displacement"], ob["displacement"], atol=1e-3)
            np.testing.assert_allclose(ob["displacement"], [0, 75], atol=1e-2)

    def test_recortar_una_zona_no_fabrica_una_perforacion(self):
        g = np.full((600, 800), 0.08, np.float32)
        g[:, 250:350] = 0.94
        self.assertEqual(motor.candidatas(g, "custom", [[0.25, 0.2, 0.5, 0.8]]), [])
        g = self.imagen()
        self.assertEqual(motor.candidatas(g, "custom", [[0.34, 0.22, 0.39, 0.28]]), [])

    def test_zonas_invalidas_no_activan_busqueda_global(self):
        for z in ([], [[0, 0, 2, 1]], [[0, 0, float("nan"), 1]], [[0.5, 0, 0.3, 1]], [[0, 0, 1]]):
            with self.subTest(z=z), self.assertRaises(ValueError):
                motor.candidatas(self.imagen(), "custom", z)

    def test_zona_admite_contornos_cortados_por_sensor(self):
        g = np.full((600, 800), 0.08, np.float32)
        g[:130, -90:] = 0.94
        g[-140:, -90:] = 0.94
        propuestas = motor.candidatas(g, "custom", [[0.8, 0, 1, 1]])
        self.assertEqual(len(propuestas), 2)
        self.assertTrue(all(a["partial_calibration"] for _, a, _ in propuestas))

    def test_referencia_vecina_solo_si_se_pide_y_con_procedencia(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d) / "source"
            self.secuencia(root, danada=4)
            args = (root, 0, None, "custom", 2, lambda *a: None, threading.Event())
            zonas = [[0.28, 0.10, 0.43, 0.85]]
            with self.assertRaisesRegex(ValueError, "No se encontraron"):
                motor.detectar(*args, indice_referencia=4, zonas_fisicas=zonas)
            p = motor.detectar(
                *args, indice_referencia=4, zonas_fisicas=zonas, comparar_vecinos=True
            )
            self.assertEqual(p["reference_index"], 3)
            self.assertEqual([r["index"] for r in p["reference_selection"]["trials"]], [4, 3, 5])
            self.assertEqual(p["reference_selection"]["requested_index"], 4)
            self.assertEqual(len(p["proposals"]), 2)
            self.assertTrue({3, 4, 5} <= set(p["sample_indices"]))
            job = Path(d) / "job"
            with patch.object(estabilizacion, "continuar_trabajo", return_value={"job": str(job)}):
                estabilizacion.iniciar_trabajo(
                    p, [0, 1], job, 2, 18, {}, lambda *a: None, threading.Event(), False
                )
            cal, _, _, _ = cargar_calibracion(job / "calibration")
            self.assertEqual(cal["profile"]["preparacion_referencias"], p["reference_selection"])
            self.assertEqual(Path(cal["reference_file"]).name, "00003.png")

    def test_vecinos_empate_y_limite_conservan_referencia_solicitada(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d) / "source"
            self.secuencia(root)
            for ref, esperadas in ((0, [0, 1]), (9, [9, 8]), (4, [4, 3, 5])):
                p = motor.detectar(
                    root,
                    0,
                    None,
                    "custom",
                    2,
                    lambda *a: None,
                    threading.Event(),
                    indice_referencia=ref,
                    zonas_fisicas=[[0.28, 0.10, 0.43, 0.85]],
                    comparar_vecinos=True,
                )
                self.assertEqual(p["reference_index"], ref)
                self.assertEqual(
                    [r["index"] for r in p["reference_selection"]["trials"]], esperadas
                )


class PreparacionReferenciasInterfazTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_busqueda_auxiliar_no_borra_referencias_comprobadas(self):
        with tempfile.TemporaryDirectory() as d, patch.object(Ventana, "iniciar_tarea") as iniciar:
            root = Path(d) / "source"
            PreparacionReferenciasTests().secuencia(root)
            zonas = [[0.28, 0.10, 0.43, 0.85]]
            p = motor.detectar(
                root,
                0,
                None,
                "custom",
                2,
                lambda *a: None,
                threading.Event(),
                indice_referencia=4,
                zonas_fisicas=zonas,
            )
            w = Ventana()
            try:
                w.fuente.setText(str(root.resolve()))
                w.secuencia = {"root": str(root.resolve()), "files": p["files"]}
                w.formato.setCurrentIndex(w.formato.findData("custom"))
                w.indice_referencia.setRange(0, 9)
                w.deslizador_referencia.setRange(0, 9)
                for caso in ("auxiliar", "automatica", "editada", "otra_referencia"):
                    with self.subTest(caso=caso):
                        anterior = copy.deepcopy(p)
                        w.mostrar_propuestas(anterior)
                        if caso == "editada":
                            anterior["proposals"][0]["manual_pending"] = True
                        if caso == "otra_referencia":
                            w.indice_referencia.setValue(3)
                        nueva = copy.deepcopy(p)
                        nueva["proposals"] = nueva["proposals"][:1]
                        nueva["reference_index"] = w.indice_referencia.value()
                        w.detectar(zonas_fisicas=None if caso == "automatica" else zonas)
                        iniciar.call_args.args[1](nueva)
                        if caso == "auxiliar":
                            self.assertIs(w.propuesta, anterior)
                            self.assertEqual(w.referencias.rowCount(), 2)
                            self.assertIn("se conservan las 2", w.estado.text())
                        else:
                            self.assertIs(w.propuesta, nueva)
            finally:
                w.cancelar_lectura_fuente()
                w.close()
                self.app.processEvents()

    def test_referencia_efectiva_y_zonas_se_muestran_y_conservan(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d) / "source"
            datos = PreparacionReferenciasTests()
            datos.secuencia(root, danada=4)
            p = motor.detectar(
                root,
                0,
                None,
                "custom",
                2,
                lambda *a: None,
                threading.Event(),
                indice_referencia=4,
                zonas_fisicas=[[0.28, 0.10, 0.43, 0.85]],
                comparar_vecinos=True,
            )
            w = Ventana()
            try:
                w.fuente.setText(str(root.resolve()))
                w.secuencia = {"root": str(root.resolve()), "files": p["files"]}
                w.indice_referencia.setRange(0, 9)
                w.deslizador_referencia.setRange(0, 9)
                w.indice_referencia.setValue(4)
                w.mostrar_propuestas(copy.deepcopy(p))
                self.assertEqual(w.indice_referencia.value(), 3)
                self.assertEqual(w.deslizador_referencia.value(), 3)
                self.assertIn("en lugar del 4", w.estado.text())
                self.assertIn("solicitada: 4", w.etiqueta_referencia.text())
                self.assertIsNotNone(w.propuesta)
                self.assertEqual(
                    w.configuracion()["busqueda_fisica"]["zones"], [[0.28, 0.10, 0.43, 0.85]]
                )
                w.comparar_referencia_vecina.setChecked(True)
                with patch.object(w, "iniciar_tarea") as iniciar:
                    w.detectar_en_zonas()
                    with patch.object(motor, "detectar") as detectar:
                        iniciar.call_args.args[0](lambda *a: None, threading.Event())
                        self.assertTrue(detectar.call_args.kwargs["comparar_vecinos"])
                        self.assertEqual(
                            detectar.call_args.kwargs["zonas_fisicas"], [[0.28, 0.10, 0.43, 0.85]]
                        )
                w.marcar_ocupado(True)
                self.assertFalse(w.detectar_en_recuadros.isEnabled())
                self.assertFalse(w.comparar_referencia_vecina.isEnabled())
                w.marcar_ocupado(False)
                w.fuente.setText(str(Path(d) / "otra"))
                self.assertIsNone(w._zonas_busqueda_guardadas)
            finally:
                w.cancelar_lectura_fuente()
                w.close()
                self.app.processEvents()

    def test_sin_recuadros_no_se_lanza_busqueda_ampliada(self):
        w = Ventana()
        try:
            with patch.object(w, "iniciar_tarea") as iniciar:
                w.detectar_en_zonas()
                iniciar.assert_not_called()
                self.assertIn("Dibuja primero", w.estado.text())
        finally:
            w.close()
            self.app.processEvents()

    def test_proyecto_recupera_zonas_y_opcion_vecina_sin_analisis(self):
        with tempfile.TemporaryDirectory() as d, patch.object(Ventana, "iniciar_tarea") as iniciar:
            root = Path(d) / "source"
            PreparacionReferenciasTests().secuencia(root)
            ruta = Path(d) / "busqueda.bisagra"
            zonas = {"source": str(root.resolve()), "zones": [[0.28, 0.10, 0.43, 0.85]]}
            w = Ventana()
            otro = Ventana()
            try:
                w.fuente.setText(str(root.resolve()))
                w._zonas_busqueda_guardadas = copy.deepcopy(zonas)
                w.comparar_referencia_vecina.setChecked(True)
                w._ruta_proyecto = str(ruta)
                w.guardar_proyecto()
                otro.abrir_proyecto(str(ruta))
                cargar, listo = iniciar.call_args.args
                listo(cargar(lambda *a: None, threading.Event()))
                self.assertEqual(otro._zonas_busqueda_guardadas, zonas)
                self.assertTrue(otro.comparar_referencia_vecina.isChecked())
                self.assertIsNone(otro.propuesta)
                otro.detectar_en_zonas()
                with patch.object(motor, "detectar") as detectar:
                    iniciar.call_args.args[0](lambda *a: None, threading.Event())
                    self.assertEqual(detectar.call_args.kwargs["zonas_fisicas"], zonas["zones"])
                    self.assertTrue(detectar.call_args.kwargs["comparar_vecinos"])
            finally:
                for ventana in (w, otro):
                    ventana.cancelar_lectura_fuente()
                    ventana.close()
                self.app.processEvents()
