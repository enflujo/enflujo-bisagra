"""Derivados reales con un solo render, muestras y publicación completa del lote."""

import copy
import hashlib
import json
import shutil
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from bisagra.entrada_salida import guardar_json_atomico, inventario
from bisagra_escritorio import exportacion as ex
from bisagra_escritorio.panel_salidas_video import PanelSalidasVideo


class ExportacionLotesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.raiz = Path(self.tmp.name)
        self.fuente = self.raiz / "originales"
        self.fuente.mkdir()
        self.trabajo = self.raiz / "trabajo"
        analisis = self.trabajo / "analysis"
        analisis.mkdir(parents=True)
        for i in range(5):
            (self.fuente / f"{i:05d}.dng").write_bytes(b"fixture")
        self.filas = [
            dict(
                ordinal=i,
                status="accepted",
                source=entrada,
                metadata={"original_shape": [24, 32]},
                matrix_source_to_reference_original=np.eye(3).tolist(),
            )
            for i, entrada in enumerate(inventario(self.fuente))
        ]
        self.filas[1]["review_decision"] = dict(action="exclude")
        guardar_json_atomico(
            analisis / "run.json",
            dict(
                run_hash="lote",
                source_root=str(self.fuente),
                selection=dict(step=1),
                calibration={"reference_meta": {"original_shape": [24, 32]}},
            ),
        )
        guardar_json_atomico(analisis / "batch_000000.json", self.filas)
        guardar_json_atomico(analisis / "progress.json", dict(complete=True, selected=5))
        self.ajustes = dict(
            rotation=0.0,
            crop=[0, 0, 32, 24],
            pad_right=0,
            pad_bottom=0,
            fps="24000/1001",
            preset="prores4444",
            run_hash="lote",
            rejected="stop",
            salidas=["prores4444", "prores422hq", "h264"],
            codificacion={"h264": {"crf": 25, "velocidad": "fast"}},
        )
        # Mantener las decisiones sintéticas sin necesitar un historial de revisión.
        parche = patch.object(
            ex,
            "cargar_analisis",
            return_value=(analisis, json.loads((analisis / "run.json").read_text()), self.filas),
        )
        parche.start()
        self.addCleanup(parche.stop)
        parche = patch.object(ex.nombres_exportacion, "fecha_exportacion", return_value="20261210")
        parche.start()
        self.addCleanup(parche.stop)

    def render(self, raiz, fila, dimensiones, ajustes):
        return np.full((24, 32, 3), 5000 + fila["ordinal"] * 10000, dtype="<u2")

    def test_parametros_por_motor_y_validacion_antes_de_exportar(self):
        cpu = ex.argumentos_codec(dict(self.ajustes, preset="h264"))
        self.assertEqual(cpu[cpu.index("-crf") + 1], "25")
        self.assertEqual(cpu[cpu.index("-preset") + 1], "fast")
        gpu = copy.deepcopy(self.ajustes)
        gpu["preset"] = "h264_nvenc"
        gpu["codificacion"]["h264_nvenc"] = dict(cq=21, velocidad="p6")
        args = ex.argumentos_codec(gpu)
        self.assertEqual(args[args.index("-cq") + 1], "21")
        self.assertNotIn("-crf", args)
        self.assertNotIn("-crf", ex.argumentos_codec(self.ajustes))
        for opciones in ({"crf": True}, {"crf": 52}, {"velocidad": "p7"}, {"cq": 18}):
            with self.subTest(opciones=opciones), self.assertRaises(ValueError):
                ex.codificacion(dict(self.ajustes, preset="h264", codificacion={"h264": opciones}))
        for salidas in ([], ["h264", "h264"], ["hevc"]):
            with self.assertRaises(ValueError):
                ex.plan_exportacion(self.trabajo, dict(self.ajustes, salidas=salidas))

    def test_plan_muestra_exclusiones_y_nombres_versionados(self):
        ajustes = dict(self.ajustes, muestra=dict(inicio=1, fotogramas=2))
        self.assertEqual(
            [f["ordinal"] for f in ex.filas_seleccionadas(self.filas, ajustes)], [2, 3]
        )
        planes = ex.plan_exportacion(self.trabajo, ajustes, self.raiz, "Pelicula")
        self.assertTrue(all(p["frames"] == 2 and p["fps"] == "24000/1001" for p in planes))
        self.assertEqual(planes[0]["nombre"], "Pelicula_muestra_20261210_prores4444_32x24_v001.mov")
        (self.raiz / (planes[0]["nombre"] + ".json")).write_text("ocupado")
        nuevos = ex.plan_exportacion(self.trabajo, ajustes, self.raiz, "Pelicula")
        self.assertTrue(all(p["version"] == 2 for p in nuevos))
        self.assertIn("_v002.mov", nuevos[0]["nombre"])
        with self.assertRaises(ValueError):
            ex.plan_exportacion(self.trabajo, ajustes, nombre="../originales")

    def test_panel_conserva_calidad_y_muestra_sin_gestion_de_configuraciones(self):
        panel = PanelSalidasVideo(self.ajustes, 4)
        try:
            panel.opciones["h264"].valor.setValue(27)
            panel.formatos["h264"].setChecked(False)
            panel.formatos["h264"].setChecked(True)
            self.assertEqual(panel.valores("18")["codificacion"]["h264"]["crf"], 27)
            panel.codificador.setCurrentIndex(1)
            panel.opciones["h264_nvenc"].valor.setValue(21)
            panel.codificador.setCurrentIndex(0)
            self.assertEqual(panel.opciones["h264"].valor.value(), 27)
            panel.muestra.setChecked(True)
            panel.inicio.setValue(2)
            self.assertFalse(hasattr(panel, "configuraciones"))
            self.assertEqual(panel.inicio.value(), 2)
            self.assertTrue(panel.muestra.isChecked())
            for control in panel.formatos.values():
                control.setChecked(False)
        finally:
            panel.close()

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
    def test_lote_real_renderiza_una_vez_por_cuadro_y_verifica_cada_archivo(self):
        ajustes = dict(self.ajustes, muestra=dict(inicio=1, fotogramas=2))
        with (
            patch.object(ex, "inspeccionar_dng", return_value={"shape": [24, 32]}),
            patch.object(ex, "dibujar_imagen", side_effect=self.render) as render,
        ):
            resultado = ex.exportar_lote(self.trabajo, self.raiz / "salidas", "Pelicula", ajustes)
        self.assertEqual(render.call_count, 2)
        self.assertEqual(len(resultado["salidas"]), 3)
        for salida in resultado["salidas"]:
            manifiesto = json.loads(Path(salida["manifest"]).read_text(encoding="utf-8"))
            self.assertEqual(manifiesto["verification"]["decoded_frames_verified"], 2)
            self.assertEqual([f["ordinal"] for f in manifiesto["source_mapping"]], [2, 3])
            self.assertEqual(manifiesto["excluded"][0]["ordinal"], 1)
            self.assertEqual(
                manifiesto["sha256"], hashlib.sha256(Path(salida["file"]).read_bytes()).hexdigest()
            )
            self.assertTrue(Path(salida["sha256"]).is_file())
        self.assertFalse(list((self.raiz / "salidas").glob("*.partial*")))

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
    def test_fallo_en_segunda_verificacion_no_publica_ninguna_salida(self):
        verificar = ex.verificar_video
        llamadas = 0

        def comprobar(*args):
            nonlocal llamadas
            # Tres comprobaciones previas; fallar en la segunda salida completa.
            llamadas += 1
            if llamadas == 5:
                raise ValueError("Fallo de verificación simulado")
            return verificar(*args)

        destino = self.raiz / "fallo"
        with (
            patch.object(ex, "inspeccionar_dng", return_value={"shape": [24, 32]}),
            patch.object(ex, "dibujar_imagen", side_effect=self.render),
            patch.object(ex, "verificar_video", side_effect=comprobar),
        ):
            with self.assertRaisesRegex(RuntimeError, "Fallo de verificación"):
                ex.exportar_lote(self.trabajo, destino, "Pelicula", self.ajustes)
        self.assertEqual(list(destino.iterdir()), [])

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
    def test_archivo_creado_durante_codificacion_se_conserva_y_se_retira_el_lote(self):
        destino = self.raiz / "conflicto"
        planes = ex.plan_exportacion(self.trabajo, self.ajustes, destino, "Pelicula")
        conflicto = Path(planes[1]["destino"])
        verificar = ex.verificar_video
        llamadas = 0

        def comprobar(*args):
            nonlocal llamadas
            llamadas += 1
            resultado = verificar(*args)
            if llamadas == 6:
                conflicto.write_bytes(b"archivo ajeno creado entretanto")
            return resultado

        with (
            patch.object(ex, "inspeccionar_dng", return_value={"shape": [24, 32]}),
            patch.object(ex, "dibujar_imagen", side_effect=self.render),
            patch.object(ex, "verificar_video", side_effect=comprobar),
        ):
            with self.assertRaises(RuntimeError):
                ex.exportar_lote(self.trabajo, destino, "Pelicula", self.ajustes)
        self.assertEqual(conflicto.read_bytes(), b"archivo ajeno creado entretanto")
        self.assertEqual(list(destino.iterdir()), [conflicto])

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
    def test_cancelacion_no_publica_ninguna_salida(self):
        destino = self.raiz / "cancelacion"
        control = threading.Event()
        with (
            patch.object(ex, "inspeccionar_dng", return_value={"shape": [24, 32]}),
            patch.object(ex, "dibujar_imagen", side_effect=self.render),
        ):
            with self.assertRaises(InterruptedError):
                ex.exportar_lote(
                    self.trabajo,
                    destino,
                    "Pelicula",
                    self.ajustes,
                    lambda n, texto: control.set() if n > 0 else None,
                    control,
                )
        self.assertEqual(list(destino.iterdir()), [])
