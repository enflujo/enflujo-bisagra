"""Protección de originales, medidas y trabajos activos durante la limpieza."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QSettings, Qt

from bisagra_escritorio import almacenamiento as disco
from bisagra_escritorio import preferencias, proyecto
from bisagra_escritorio.estabilizacion import bloqueo_escritura


class AlmacenamientoTests(unittest.TestCase):
    def setUp(self):
        self.temporal = tempfile.TemporaryDirectory()
        self.raiz = Path(self.temporal.name)
        self.fuente = self.raiz / "originales"
        self.fuente.mkdir()
        (self.fuente / "original.png").write_bytes(b"original")
        self.trabajos = self.raiz / "trabajos"
        self.trabajos.mkdir()

    def tearDown(self):
        self.temporal.cleanup()

    def crear(self, nombre="prueba"):
        job = self.trabajos / nombre
        (job / "analysis").mkdir(parents=True)
        spec = {"source_root": str(self.fuente), "calibration": {}, "selection": {}}
        (job / "analysis" / "run.json").write_text(json.dumps(spec), encoding="utf-8")
        (job / "analysis/batch_000000.json").write_text('[{"ordinal": 0}]', encoding="utf-8")
        (job / "analysis/review_decisions.json").write_text('{"history": []}', encoding="utf-8")
        (job / "calibration").mkdir()
        (job / "calibration/calibration.json").write_text("{}", encoding="utf-8")
        (job / "calibration/templates.npz").write_bytes(b"plantillas de prueba")
        (job / "entrega.mp4").write_bytes(b"exportacion")
        for nombre in disco.CACHES:
            (job / nombre).mkdir()
            (job / nombre / "vista.jpg").write_bytes(b"cache")
        return job

    def test_inventario_distingue_proyectos_y_cache_y_limpieza_conserva_medidas(self):
        job = self.crear()
        otro = self.crear("sin_proyecto")
        ruta = self.raiz / "guardado.bisagra"
        proyecto.guardar(ruta, {"source": str(self.fuente)}, job)
        filas, avisos = disco.inventario([self.trabajos], [ruta], job)
        self.assertEqual(avisos, [])
        self.assertEqual(len(filas), 2)
        vinculada = next(f for f in filas if f["abierto"])
        self.assertEqual(vinculada["proyectos"], [str(ruta)])
        self.assertGreater(vinculada["cache"], 0)
        self.assertGreater(vinculada["total"], vinculada["cache"])
        antes = {p.name: p.read_bytes() for p in (job / "analysis").iterdir()}
        disco.limpiar_cache(job)
        for nombre, contenido in antes.items():
            self.assertEqual((job / "analysis" / nombre).read_bytes(), contenido)
        self.assertEqual((job / "entrega.mp4").read_bytes(), b"exportacion")
        self.assertTrue(all(not (job / n).exists() for n in disco.CACHES))
        self.assertEqual((self.fuente / "original.png").read_bytes(), b"original")
        self.assertTrue(otro.exists())

    def test_eliminar_analisis_protege_abierto_y_originales(self):
        job = self.crear()
        otro = self.crear("conservar")
        with self.assertRaisesRegex(ValueError, "abierto"):
            disco.eliminar_analisis(job, job)
        disco.eliminar_analisis(job)
        self.assertFalse(job.exists())
        self.assertTrue(otro.exists())
        self.assertEqual((self.fuente / "original.png").read_bytes(), b"original")

    def test_no_limpia_ni_elimina_un_analisis_en_uso(self):
        job = self.crear()
        with bloqueo_escritura(job / "analysis"):
            with self.assertRaises(ValueError):
                disco.limpiar_cache(job)
            with self.assertRaises(ValueError):
                disco.eliminar_analisis(job)
            self.assertTrue((job / ".preview_cache" / "vista.jpg").exists())
            self.assertTrue((job / "analysis" / "run.json").exists())

    def test_no_borra_una_carpeta_que_contiene_originales(self):
        job = self.crear()
        spec = job / "analysis" / "run.json"
        datos = json.loads(spec.read_text())
        datos["source_root"] = str(job / "originales")
        spec.write_text(json.dumps(datos))
        with self.assertRaisesRegex(ValueError, "solapa"):
            disco.eliminar_analisis(job)
        self.assertTrue(spec.exists())

    def test_no_sigue_uniones_hacia_archivos_externos(self):
        import subprocess

        job = self.crear()
        destino = job / "externos"
        if os.name == "nt":
            resultado = subprocess.run(
                ["cmd", "/c", "mklink", "/J", str(destino), str(self.fuente)], capture_output=True
            )
            if resultado.returncode:
                self.skipTest("No se pudo crear una unión de prueba")
        else:
            destino.symlink_to(self.fuente, target_is_directory=True)
        try:
            with self.assertRaisesRegex(ValueError, "enlaces"):
                disco.eliminar_analisis(job)
            self.assertEqual((self.fuente / "original.png").read_bytes(), b"original")
        finally:
            destino.rmdir() if os.name == "nt" else destino.unlink()

    def test_recientes_persisten_sin_duplicados_y_se_abren_desde_el_menu(self):
        from PySide6.QtWidgets import QApplication

        from bisagra_escritorio.aplicacion import Ventana

        app = QApplication.instance() or QApplication([])
        ajustes = QSettings(str(self.raiz / "preferencias.ini"), QSettings.IniFormat)
        ruta = self.raiz / "uno.bisagra"
        proyecto.guardar(ruta, {"source": ""})
        with patch.object(preferencias, "ajustes", return_value=ajustes):
            for i in range(13):
                preferencias.recordar_proyecto(self.raiz / f"{i}.bisagra")
            preferencias.recordar_proyecto(ruta)
            preferencias.recordar_proyecto(ruta)
            self.assertEqual(len(preferencias.lista("proyectos_recientes")), 10)
            ajustes.sync()
            self.assertEqual(
                QSettings(str(self.raiz / "preferencias.ini"), QSettings.IniFormat).value(
                    "proyectos_recientes"
                )[0],
                str(ruta),
            )
            with patch.object(Ventana, "iniciar_tarea"):
                ventana = Ventana()
            try:
                with patch.object(ventana, "abrir_proyecto") as abrir:
                    ventana.actualizar_recientes()
                    ventana.menu_recientes.actions()[0].trigger()
                    abrir.assert_called_once_with(str(ruta))
                with patch.object(
                    ventana, "iniciar_tarea", side_effect=lambda fn, hecho: hecho(fn(None, None))
                ):
                    ventana.abrir_proyecto(str(ruta))
                    self.assertEqual(ventana._ruta_proyecto, str(ruta))
                    self.assertEqual(preferencias.lista("proyectos_recientes")[0], str(ruta))
            finally:
                ventana.close()
                app.processEvents()

    def test_panel_muestra_espacio_limpia_y_confirma_antes_de_eliminar(self):
        import time

        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QApplication, QMessageBox

        from bisagra_escritorio.aplicacion import Ventana
        from bisagra_escritorio.dialogo_almacenamiento import DialogoAlmacenamiento
        from bisagra_escritorio.interfaz import aplicar_estilo

        app = QApplication.instance() or QApplication([])
        aplicar_estilo(app)
        ajustes = QSettings(str(self.raiz / "panel.ini"), QSettings.IniFormat)
        job = self.crear("Analisis_de_prueba")
        ruta = self.raiz / "Proyecto_de_prueba.bisagra"
        proyecto.guardar(ruta, {"source": str(self.fuente)}, job)

        def esperar(condicion):
            limite = time.monotonic() + 10
            while not condicion():
                app.processEvents()
                # Ceder el GIL al trabajador de Python mientras Qt espera.
                # qWait puede retenerlo y agotar el plazo durante el inventario.
                time.sleep(0.005)
                self.assertLess(time.monotonic(), limite)
            app.processEvents()

        with patch.object(preferencias, "ajustes", return_value=ajustes):
            with patch.object(Ventana, "iniciar_tarea"):
                ventana = Ventana()
            ventana.salida.setText(str(self.trabajos))
            panel = DialogoAlmacenamiento(ventana, self.trabajos, self.raiz)
            panel.show()
            try:
                esperar(lambda: not panel.ocupado())
                self.assertEqual(len(panel.filas), 1)
                self.assertTrue(panel.limpiar.isEnabled())
                self.assertIn("1 análisis", panel.resumen.text())
                capturas = Path("results/revisiones_gui")
                capturas.mkdir(parents=True, exist_ok=True)
                panel.grab().save(str(capturas / "almacenamiento.png"))
                panel.limpiar.click()
                esperar(lambda: not panel.ocupado() and panel.filas[0]["cache"] == 0)
                self.assertFalse(panel.limpiar.isEnabled())
                self.assertTrue((job / "analysis" / "run.json").exists())
                with patch.object(QMessageBox, "exec", return_value=QMessageBox.No):
                    panel.eliminar.click()
                self.assertTrue(job.exists())
                avisos = []

                def confirmar(aviso):
                    avisos.append((aviso.text(), aviso.detailedText()))
                    return QMessageBox.Yes

                with patch.object(QMessageBox, "exec", new=confirmar):
                    panel.eliminar.click()
                self.assertIn("Proyecto_de_prueba", avisos[-1][1])
                esperar(lambda: not panel.ocupado() and not panel.filas)
                self.assertFalse(job.exists())
                self.assertTrue(ruta.exists())
                self.assertTrue(self.fuente.exists())

                abierto = self.crear("A_abierto")
                bloqueado = self.crear("B_en_uso")
                libre1 = self.crear("C_libre")
                libre2 = self.crear("D_libre")
                panel.activo = str(abierto)
                panel.escanear()
                esperar(lambda: not panel.ocupado() and len(panel.filas) == 4)
                # Selección con ratón, Ctrl, Mayús y selección completa.
                panel.quitar_seleccion.click()
                self.assertEqual(panel.seleccionados(), [])
                self.assertFalse(panel.eliminar.isEnabled())
                self.assertFalse(panel.limpiar.isEnabled())

                def pulsar(indice, modificador=Qt.NoModifier):
                    rectangulo = panel.tabla.visualItemRect(panel.tabla.item(indice, 0))
                    QTest.mouseClick(
                        panel.tabla.viewport(), Qt.LeftButton, modificador, rectangulo.center()
                    )

                pulsar(0)
                pulsar(2, Qt.ControlModifier)
                self.assertEqual(
                    [f["ruta"] for f in panel.seleccionados()], [str(abierto), str(libre1)]
                )
                pulsar(1)
                pulsar(3, Qt.ShiftModifier)
                self.assertEqual(len(panel.seleccionados()), 3)
                panel.seleccionar_todos.click()
                self.assertEqual(len(panel.seleccionados()), 4)
                self.assertIn("4 análisis", panel.seleccion.text())
                self.assertFalse(panel.abrir.isEnabled())
                panel.grab().save(str(capturas / "almacenamiento_multiple.png"))
                with bloqueo_escritura(bloqueado / "analysis"):
                    panel.limpiar.click()
                    esperar(
                        lambda: (
                            not panel.ocupado() and sum(f["cache"] > 0 for f in panel.filas) == 1
                        )
                    )
                    self.assertEqual(len(panel.seleccionados()), 4)
                    self.assertTrue((bloqueado / ".preview_cache").exists())
                    self.assertTrue(
                        all(not (p / ".preview_cache").exists() for p in (abierto, libre1, libre2))
                    )
                    self.assertIn(str(bloqueado), panel.estado.text())
                    panel.seleccionar_todos.click()
                    with patch.object(QMessageBox, "exec", new=confirmar):
                        panel.eliminar.click()
                    self.assertIn("3 análisis", avisos[-1][0])
                    self.assertIn("omitirá", avisos[-1][0])
                    for p in (bloqueado, libre1, libre2):
                        self.assertIn(str(p), avisos[-1][1])
                    self.assertNotIn(str(abierto), avisos[-1][1])
                    esperar(lambda: not panel.ocupado() and len(panel.filas) == 2)
                    self.assertTrue(abierto.exists())
                    self.assertTrue(bloqueado.exists())
                    self.assertFalse(libre1.exists())
                    self.assertFalse(libre2.exists())
                    self.assertIn("Omitidos: 1", panel.estado.text())
                    self.assertIn(str(bloqueado), panel.estado.text())
                self.assertEqual((self.fuente / "original.png").read_bytes(), b"original")
            finally:
                esperar(lambda: not panel.ocupado())
                panel.close()
                ventana.close()
                app.processEvents()
