"""Traslado de proyectos sin el análisis ni las rutas del computador de origen."""

import base64
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import test_revision_estabilizacion as fixtures

from bisagra.entrada_salida import inventario_fuente
from bisagra_escritorio import (
    estabilizacion,
    exportacion,
    motor,
    nombres_exportacion,
    proyecto,
    revision,
)


class ProyectoPortatilTests(unittest.TestCase):
    def test_historial_exportacion_viaja_con_proyecto_y_continua_en_otro_destino(self):
        with tempfile.TemporaryDirectory() as d:
            raiz = Path(d)
            ruta, fuente, trabajo, copia = self.preparar(raiz)
            nombres_exportacion.reservar(
                trabajo,
                raiz / "salidas",
                "rollo07",
                "20261210",
                [dict(preset="h264", width=800, height=600)],
            )
            # Una reserva interrumpida conserva su número al trasladar el proyecto.
            (trabajo / "exportaciones/v002.json").write_bytes(b"")
            proyecto.guardar(ruta, {"source": str(fuente)}, trabajo)
            datos = proyecto.recuperar(proyecto.cargar(ruta), raiz / "local", copia)
            self.assertTrue((Path(datos["job"]) / "exportaciones/v001.json").is_file())
            self.assertEqual(
                nombres_exportacion.siguiente_version(
                    datos["job"], raiz / "otro_destino", "rollo07"
                ),
                3,
            )

    def preparar(self, raiz):
        fuente = raiz / "fotos"
        propuesta = fixtures.EstabilizacionTests().propuesta(fuente, 4)
        trabajo = raiz / "analisis_original"
        estado = motor.ejecutar(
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
        revision.guardar_decision(trabajo, estado["raw_rows"][0], "keep", "Revisión conservada")
        ruta = raiz / "pelicula.bisagra"
        proyecto.guardar(ruta, {"source": str(fuente), "playback_fps": 24}, trabajo)
        copia = raiz / "otras_fotos"
        shutil.copytree(fuente, copia, copy_function=shutil.copyfile)
        for p in copia.iterdir():
            os.utime(p, ns=(p.stat().st_atime_ns, p.stat().st_mtime_ns + 10000000000))
        return ruta, fuente, trabajo, copia

    def test_traslado_conserva_medidas_revision_calibracion_y_exportacion(self):
        with tempfile.TemporaryDirectory() as d:
            raiz = Path(d)
            ruta, fuente, trabajo, copia = self.preparar(raiz)
            antes = estabilizacion.abrir_estado(trabajo)
            contenido = ruta.read_bytes()
            shutil.rmtree(trabajo)
            shutil.rmtree(fuente)
            datos = proyecto.recuperar(proyecto.cargar(ruta), raiz / "local", copia)
            despues = estabilizacion.abrir_estado(datos["job"])
            self.assertEqual(despues["spec"]["source_root"], str(copia))
            self.assertEqual(antes["spec"]["run_hash"], despues["spec"]["run_hash"])
            self.assertEqual(despues["rows"][0]["review_decision"]["action"], "keep")
            for a, b in zip(antes["raw_rows"], despues["raw_rows"]):
                self.assertEqual(a["matrix"], b["matrix"])
                exportacion.ruta_verificada(copia, b)
            inventario_fuente(despues["spec"])
            from bisagra.proceso import cargar_calibracion

            cargar_calibracion(Path(datos["job"]) / "calibration")
            from bisagra_escritorio.panel_exportar_datos import escribir_datos

            self.assertEqual(
                escribir_datos(datos["job"], raiz / "medidas.json", "json")["frames"], 4
            )
            self.assertEqual(ruta.read_bytes(), contenido)
            proyecto.guardar(ruta, datos["configuracion"], datos["job"])
            self.assertIn("estabilizacion", proyecto.cargar(ruta))

    def test_rechaza_foto_distinta_del_mismo_tamano(self):
        with tempfile.TemporaryDirectory() as d:
            raiz = Path(d)
            ruta, _, trabajo, copia = self.preparar(raiz)
            p = copia / "00001.png"
            contenido = p.read_bytes()
            p.write_bytes(contenido[:-1] + bytes([contenido[-1] ^ 1]))
            antes = (trabajo / "analysis/run.json").read_bytes()
            with self.assertRaisesRegex(ValueError, "no coincide.*00001"):
                proyecto.recuperar(proyecto.cargar(ruta), raiz / "local", copia)
            self.assertFalse((raiz / "local").exists())
            self.assertEqual((trabajo / "analysis/run.json").read_bytes(), antes)

    def test_recupera_analisis_borrado_con_fuente_disponible(self):
        with tempfile.TemporaryDirectory() as d:
            raiz = Path(d)
            ruta, _, trabajo, _ = self.preparar(raiz)
            antes = (trabajo / "analysis/batch_000000.json").read_bytes()
            shutil.rmtree(trabajo)
            datos = proyecto.recuperar(proyecto.cargar(ruta), raiz / "local")
            self.assertEqual(
                (Path(datos["job"]) / "analysis/batch_000000.json").read_bytes(), antes
            )

    def test_guardado_fallido_conserva_proyecto_transportable_anterior(self):
        for faltante in (
            "analysis/run.json",
            "analysis/batch_000000.json",
            "calibration/templates.npz",
        ):
            with self.subTest(faltante=faltante), tempfile.TemporaryDirectory() as d:
                raiz = Path(d)
                ruta, fuente, trabajo, _ = self.preparar(raiz)
                antes = ruta.read_bytes()
                (trabajo / faltante).unlink()
                with self.assertRaises(ValueError):
                    proyecto.guardar(ruta, {"source": str(fuente)}, trabajo)
                self.assertEqual(ruta.read_bytes(), antes)
                self.assertEqual(proyecto.cargar(ruta)["estabilizacion"]["fotogramas_guardados"], 4)

    def test_no_extrae_rutas_fuera_del_destino(self):
        with tempfile.TemporaryDirectory() as d:
            raiz = Path(d)
            datos = {
                "configuracion": {"source": str(raiz / "fotos")},
                "estabilizacion": {
                    "archivos": {"../intruso.json": base64.b64encode(b"{}").decode()},
                },
            }
            with self.assertRaisesRegex(ValueError, "no permitido"):
                proyecto.recuperar(datos, raiz / "local")
            self.assertFalse((raiz / "intruso.json").exists())

    def test_no_sobrescribe_proyecto_si_falla_la_reubicacion(self):
        from bisagra_escritorio.aplicacion import Ventana

        with tempfile.TemporaryDirectory() as d:
            raiz = Path(d)
            ruta, _, _, copia = self.preparar(raiz)
            antes = ruta.read_bytes()
            (copia / "00001.png").unlink()
            with patch.object(Ventana, "iniciar_tarea") as iniciar:
                w = Ventana()
                try:
                    w._aplicar_proyecto(str(ruta), proyecto.cargar(ruta), copia)
                    with self.assertRaisesRegex(ValueError, "Falta un original"):
                        iniciar.call_args.args[0](None, None)
                    with patch.object(w, "mostrar_error") as error:
                        w.guardar_proyecto()
                        error.assert_called_once()
                        self.assertIn("No se sobrescribió", error.call_args.args[0])
                    self.assertEqual(ruta.read_bytes(), antes)
                finally:
                    w.close()

    def test_interfaz_pide_carpeta_y_abre_estabilizacion_sin_recalcular(self):
        from PySide6.QtWidgets import QFileDialog
        from test_flujo_publicacion import PublicationInterfaceTests

        from bisagra_escritorio.aplicacion import Ventana

        with tempfile.TemporaryDirectory() as d:
            raiz = Path(d)
            ruta, fuente, trabajo, copia = self.preparar(raiz)
            shutil.rmtree(fuente)
            shutil.rmtree(trabajo)
            equipo = {
                "recommended_workers": 2,
                "logical_cpus": 2,
                "gpu": "prueba",
                "encoder": "libx264",
            }
            with patch.object(motor, "detectar_equipo", return_value=equipo):
                w = Ventana()
                ayudante = PublicationInterfaceTests()
                from PySide6.QtWidgets import QApplication

                ayudante.aplicacion = QApplication.instance()
                esperar = ayudante.wait
                esperar(lambda: not w.trabajador.isRunning())
                try:
                    with (
                        patch.object(
                            QFileDialog, "getExistingDirectory", return_value=str(copia)
                        ) as elegir,
                        patch.object(w, "mostrar_error") as error,
                        patch("bisagra_escritorio.aplicacion.TRABAJOS", raiz / "local"),
                        patch.object(motor, "ejecutar") as calcular,
                    ):
                        w.abrir_proyecto(str(ruta))
                        esperar(lambda: not w.trabajador.isRunning() and not w._cargando_proyecto)
                        elegir.assert_called_once()
                        error.assert_not_called()
                        calcular.assert_not_called()
                    self.assertEqual(w.fuente.text(), str(copia))
                    self.assertEqual(len(w.resultado["rows"]), 4)
                finally:
                    w.close()
                    esperar(
                        lambda: (
                            not any(
                                t and t.isRunning()
                                for t in (
                                    w.trabajador,
                                    w._lector_fuente,
                                    w._lector_fotogramas,
                                    w._consulta,
                                )
                            )
                        )
                    )
                    ayudante.aplicacion.processEvents()
                    w.close()
