"""Contratos de encuadre, color, codificación y verificación de la entrega de vídeo."""

import copy
import json
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from fractions import Fraction
from pathlib import Path
from unittest.mock import Mock, patch

import cv2
import numpy as np

from bisagra.entrada_salida import guardar_json_atomico, inventario
from bisagra_escritorio import exportacion as ex
from bisagra_escritorio.puente_resolve import parametros_fusion


def decodificar(ruta, ancho, alto):
    """Comprueba píxeles usando FFmpeg, sin exigir videoio en OpenCV headless."""
    datos = subprocess.run(
        [
            shutil.which("ffmpeg"),
            "-v",
            "error",
            "-i",
            str(ruta),
            "-map",
            "0:v:0",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "bgr24",
            "pipe:1",
        ],
        capture_output=True,
        check=True,
        timeout=30,
    ).stdout
    return np.frombuffer(datos, dtype=np.uint8).reshape(-1, alto, ancho, 3)


class ExportTests(unittest.TestCase):
    def ajustes(self):
        return dict(
            rotation=0.0,
            crop=[0, 0, 101, 81],
            pad_right=0,
            pad_bottom=0,
            fps="24000/1001",
            preset="prores4444",
            rejected="stop",
            run_hash="test",
        )

    def test_composed_rotation_crop_and_pixel_centers(self):
        s = self.ajustes()
        s.update(rotation=90, crop=[5, 7, 90, 70])
        m = np.eye(3)
        m[:2, 2] = [3, -2]
        p = np.array([19, 23, 1.0])
        # Independent 90-degree rotation around (50,40): (x,y) -> (y+10,90-x).
        stabilized = m @ p
        esperado = [stabilized[1] + 10 - 5, 90 - stabilized[0] - 7, 1]
        np.testing.assert_allclose(ex.componer(m, [81, 101], s) @ p, esperado, atol=1e-12)

    def test_mirrors_after_rotation_preserve_pixel_centers_before_crop(self):
        for horizontal, vertical in [(True, False), (False, True), (True, True)]:
            with self.subTest(horizontal=horizontal, vertical=vertical):
                s = self.ajustes()
                s.update(
                    rotation=90,
                    crop=[5, 7, 90, 70],
                    flip_horizontal=horizontal,
                    flip_vertical=vertical,
                )
                # Source (19,23) rotates to (33,71), then mirrors about canvas axes.
                esperado = [
                    (100 - 33 if horizontal else 33) - 5,
                    (80 - 71 if vertical else 71) - 7,
                    1,
                ]
                np.testing.assert_allclose(
                    ex.componer(np.eye(3), [81, 101], s) @ [19, 23, 1], esperado, atol=1e-12
                )

    def test_mirrored_preview_and_export_agree_on_crop_and_bottom_padding(self):
        from bisagra_escritorio import previsualizacion

        with tempfile.TemporaryDirectory() as d:
            raiz = Path(d)
            (raiz / "source.dng").write_bytes(b"fixture")
            fila = dict(
                status="accepted",
                source=inventario(raiz)[0],
                matrix_source_to_reference_original=np.eye(3).tolist(),
            )
            yy, xx = np.indices((81, 101))
            lineal = np.stack([xx % 2, yy % 2, (xx // 3 + yy // 5) % 2], axis=2).astype(np.float32)
            for horizontal, vertical in [
                (False, False),
                (True, False),
                (False, True),
                (True, True),
            ]:
                with self.subTest(horizontal=horizontal, vertical=vertical):
                    s = self.ajustes()
                    s.update(
                        crop=[2, 3, 20, 10],
                        pad_bottom=4,
                        flip_horizontal=horizontal,
                        flip_vertical=vertical,
                    )
                    esperado = lineal
                    if horizontal:
                        esperado = esperado[:, ::-1]
                    if vertical:
                        esperado = esperado[::-1]
                    esperado = esperado[3:13, 2:22]
                    salida = ex.dibujar_imagen(raiz, fila, [81, 101], s, linear=lineal)
                    vista, vacio = previsualizacion.representacion(
                        np.uint8(lineal * 255), fila, [81, 101], s
                    )
                    np.testing.assert_array_equal(salida[:10], np.uint16(esperado * 65535))
                    np.testing.assert_array_equal(vista[:10], np.uint8(esperado * 255))
                    self.assertFalse(salida[10:].any())
                    self.assertTrue((vista[10:] == [150, 45, 190]).all())
                    self.assertAlmostEqual(vacio, 4 / 14)
                    s["pad_bottom"] = 0
                    vista, vacio = previsualizacion.representacion(
                        np.uint8(lineal * 255), fila, [81, 101], s
                    )
                    self.assertEqual(vista.shape[:2], (10, 20))
                    self.assertEqual(vacio, 0)

    def test_rejected_is_explicit_and_does_not_modify_estimates(self):
        fila = dict(
            status="review", matrix_source_to_reference_original=None, source={"name": "x.dng"}
        )
        original = copy.deepcopy(fila)
        s = self.ajustes()
        with self.assertRaisesRegex(ValueError, "Sin corrección"):
            ex.matriz_efectiva(fila, s)
        s["rejected"] = "uncorrected"
        np.testing.assert_array_equal(ex.matriz_efectiva(fila, s), np.eye(3))
        self.assertEqual(fila, original)
        fila.update(
            status="accepted",
            matrix_source_to_reference_original=[[1, 0, 0], [0, 1, float("nan")], [0, 0, 1]],
        )
        with self.assertRaisesRegex(ValueError, "Matriz inválida"):
            ex.matriz_efectiva(fila, s)

    def test_fractional_fps_and_invalid_crop(self):
        s = self.ajustes()
        self.assertEqual(str(ex.validar_ajustes(s, [81, 101])[2]), "24000/1001")
        s["crop"] = [5, 0, 101, 81]
        with self.assertRaises(ValueError):
            ex.validar_ajustes(s, [81, 101])
        s = self.ajustes()
        s["fps"] = "0/0"
        with self.assertRaises(ValueError):
            ex.validar_ajustes(s, [81, 101])

    def test_padding_does_not_reveal_pixels_beyond_crop(self):
        with tempfile.TemporaryDirectory() as d:
            raiz = Path(d)
            (raiz / "source.dng").write_bytes(b"fixture")
            fila = dict(
                status="accepted",
                source=inventario(raiz)[0],
                matrix_source_to_reference_original=np.eye(3).tolist(),
            )
            s = self.ajustes()
            s.update(crop=[2, 3, 20, 10], pad_right=3, pad_bottom=2)
            with patch.object(ex, "leer_lineal", return_value=np.ones((81, 101, 3), np.float32)):
                imagen = ex.dibujar_imagen(raiz, fila, [81, 101], s)
            self.assertEqual(imagen.shape, (12, 23, 3))
            self.assertTrue((imagen[:10, :20] == 65535).all())
            self.assertFalse(imagen[10:].any())
            self.assertFalse(imagen[:, 20:].any())

    def test_changed_source_and_cancel(self):
        with tempfile.TemporaryDirectory() as d:
            raiz = Path(d)
            p = raiz / "0.dng"
            p.write_bytes(b"x")
            fila = {"source": inventario(raiz)[0]}
            p.write_bytes(b"xx")
            with self.assertRaisesRegex(ValueError, "cambió"):
                ex.ruta_verificada(raiz, fila)
        cancelacion = threading.Event()
        cancelacion.set()
        with self.assertRaises(InterruptedError):
            ex.ejecutar_comando(["not-a-command"], cancelacion)

    def test_encoder_finalization_can_exceed_two_minutes(self):
        proceso = Mock(returncode=0)
        proceso.poll.side_effect = [None, None, None, 0]
        cancelacion = Mock()
        cancelacion.is_set.return_value = False
        reloj = [0.0]

        def esperar(_):
            reloj[0] += 61

        cancelacion.wait.side_effect = esperar
        avisos = []
        with patch.object(ex.time, "monotonic", side_effect=lambda: reloj[0]):
            segundos = ex.finalizar_codificador(
                proceso, cancelacion, lambda n, t: avisos.append((n, t))
            )
        self.assertEqual(segundos, 183)
        self.assertTrue(all(n == 90 for n, _ in avisos))
        self.assertIn("122 s", avisos[-1][1])
        proceso.kill.assert_not_called()

    def test_encoder_finalization_remains_cancellable_and_reports_failure(self):
        proceso = Mock(returncode=0)
        proceso.poll.return_value = None
        cancelacion = threading.Event()
        with self.assertRaises(InterruptedError):
            ex.finalizar_codificador(proceso, cancelacion, lambda *a: cancelacion.set())
        proceso = Mock(returncode=1)
        proceso.poll.return_value = 1
        with self.assertRaisesRegex(RuntimeError, "Falló el codificador"):
            ex.finalizar_codificador(proceso, threading.Event(), lambda *a: None)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
    def test_parallel_export_preserves_order_counts_decoded_frames_and_cancels(self):
        with tempfile.TemporaryDirectory() as d:
            raiz = Path(d)
            fuente = raiz / "source"
            fuente.mkdir()
            trabajo = raiz / "job"
            analisis = trabajo / "analysis"
            analisis.mkdir(parents=True)
            for i in range(3):
                (fuente / f"{i:05d}.dng").write_bytes(b"fixture")
            filas = [
                dict(
                    ordinal=i,
                    status="accepted",
                    source=entrada,
                    metadata={"original_shape": [24, 32]},
                    matrix_source_to_reference_original=np.eye(3).tolist(),
                )
                for i, entrada in enumerate(inventario(fuente))
            ]
            guardar_json_atomico(
                analisis / "run.json",
                {
                    "run_hash": "test",
                    "source_root": str(fuente),
                    "selection": {"start": 0, "count": 3, "step": 1},
                    "calibration": {"reference_meta": {"original_shape": [24, 32]}},
                },
            )
            guardar_json_atomico(analisis / "batch_000000.json", filas)
            guardar_json_atomico(analisis / "progress.json", {"complete": True, "selected": 3})
            settings = self.ajustes()
            settings.update(crop=[0, 0, 32, 24], preset="h264", fps="24")

            def representacion(raiz, fila, dimensiones, settings):
                time.sleep((2 - fila["ordinal"]) * 0.02)
                return np.full((24, 32, 3), 10000 + fila["ordinal"] * 18000, dtype="<u2")

            with (
                patch.object(ex, "inspeccionar_dng", return_value={"shape": [24, 32]}),
                patch.object(ex, "dibujar_imagen", side_effect=representacion),
                patch.object(ex, "cantidad_tareas_imagen", return_value=3),
            ):
                resultado = ex.exportar_video(trabajo, raiz / "ordered.mp4", settings)
                manifiesto = json.loads(Path(resultado["manifest"]).read_text())
                self.assertEqual(manifiesto["performance"]["render_workers"], 3)
                self.assertEqual(manifiesto["verification"]["decoded_frames_verified"], 3)
                means = [imagen.mean() for imagen in decodificar(resultado["file"], 32, 24)]
                self.assertEqual(len(means), 3)
                self.assertTrue(means[0] < means[1] < means[2])
                with self.assertRaisesRegex(ValueError, "decodificados"):
                    ex.verificar_video(
                        resultado["file"],
                        settings,
                        32,
                        24,
                        4,
                        shutil.which("ffmpeg"),
                        shutil.which("ffprobe"),
                        threading.Event(),
                    )
                cancelacion = threading.Event()
                with self.assertRaises(InterruptedError):
                    ex.exportar_video(
                        trabajo,
                        raiz / "cancelled.mp4",
                        settings,
                        lambda n, t: cancelacion.set() if n > 0 else None,
                        cancelacion,
                    )
            self.assertFalse((raiz / "cancelled.mp4").exists())
            self.assertFalse(list(raiz.glob("*.partial*")))

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
    def test_motion_preview_encodes_final_geometry_reuses_proxies_and_cancels(self):
        from bisagra_escritorio import previsualizacion

        with tempfile.TemporaryDirectory() as d:
            raiz = Path(d)
            fuente = raiz / "source"
            fuente.mkdir()
            trabajo = raiz / "job"
            trabajo.mkdir()
            for i in range(3):
                (fuente / f"{i:05d}.dng").write_bytes(b"fixture")
            filas = [
                dict(
                    ordinal=i,
                    status="accepted",
                    source=entrada,
                    matrix_source_to_reference_original=np.eye(3).tolist(),
                )
                for i, entrada in enumerate(inventario(fuente))
            ]
            s = self.ajustes()
            s.update(
                crop=[2, 3, 20, 10],
                pad_bottom=4,
                flip_horizontal=True,
                flip_vertical=True,
                fps="24",
            )
            imagen = np.full((81, 101, 3), 200, np.uint8)
            with patch.object(previsualizacion, "color", return_value=imagen) as color:
                resultado = previsualizacion.preparar_movimiento(
                    trabajo, fuente, filas, [81, 101], s, lambda *a: None, threading.Event()
                )
                self.assertEqual(color.call_count, 3)
            datos = subprocess.check_output(
                [
                    shutil.which("ffprobe"),
                    "-v",
                    "error",
                    "-select_streams",
                    "v:0",
                    "-show_entries",
                    "stream=r_frame_rate",
                    "-of",
                    "json",
                    resultado["path"],
                ],
                timeout=30,
            )
            self.assertEqual(Fraction(json.loads(datos)["streams"][0]["r_frame_rate"]), 24)
            decodificados = decodificar(resultado["path"], 20, 14)
            self.assertEqual(len(decodificados), 3)
            self.assertEqual(decodificados[0].shape, (14, 20, 3))
            self.assertLess(decodificados[0][11:].mean(), 10)
            self.assertGreater(decodificados[0][:9].mean(), 180)
            with patch.object(
                previsualizacion,
                "color",
                side_effect=AssertionError("Reuse color proxies after reframing"),
            ):
                s["flip_vertical"] = False
                previsualizacion.preparar_movimiento(
                    trabajo, fuente, filas, [81, 101], s, lambda *a: None, threading.Event()
                )
                cancelacion = threading.Event()
                with self.assertRaises(InterruptedError):
                    previsualizacion.preparar_movimiento(
                        trabajo,
                        fuente,
                        filas,
                        [81, 101],
                        s,
                        lambda *a: cancelacion.set(),
                        cancelacion,
                    )
            self.assertFalse(list((trabajo / ".motion_preview").glob("*.writing*")))
            (fuente / "00000.dng").write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "cambió"):
                previsualizacion.color_movimiento(trabajo, fuente, filas[0], [81, 101])

    def test_fusion_rigid_mapping_roundtrip(self):
        dimensiones = [3040, 4056]
        h, w = dimensiones
        m = np.eye(3)
        m[:2] = cv2.getRotationMatrix2D((1777, 900), 1.7, 1)
        m[:2, 2] += [12.4, -8.1]
        p = parametros_fusion(m, dimensiones)
        rebuilt = np.eye(3)
        rebuilt[:2] = cv2.getRotationMatrix2D(((w - 1) / 2, (h - 1) / 2), p["angle"], 1)
        rebuilt[:2, 2] += [(p["center"][0] - 0.5) * w, -(p["center"][1] - 0.5) * h]
        np.testing.assert_allclose(m, rebuilt, atol=1e-12)
        with self.assertRaises(ValueError):
            parametros_fusion(np.diag([2, 2, 1]), dimensiones)

    def test_legacy_analysis_settings_are_isolated_and_incomplete_refused(self):
        with tempfile.TemporaryDirectory() as d:
            raiz = Path(d)
            trabajo = raiz / "historical"
            trabajo.mkdir()
            especificacion = dict(
                run_hash="test", calibration={"reference_meta": {"original_shape": [81, 101]}}
            )
            guardar_json_atomico(trabajo / "run.json", especificacion)
            guardar_json_atomico(trabajo / "batch_000000.json", [{"ordinal": 0}])
            guardar_json_atomico(trabajo / "progress.json", dict(complete=False, selected=2))
            with self.assertRaisesRegex(ValueError, "terminado"):
                ex.ajustes_iniciales(trabajo)
            guardar_json_atomico(trabajo / "progress.json", dict(complete=True, selected=1))
            s = ex.ajustes_iniciales(trabajo)
            s["rotation"] = 1.7
            ex.guardar_ajustes(trabajo, s)
            self.assertEqual(ex.cargar_ajustes(trabajo)["rotation"], 1.7)
            self.assertTrue((trabajo / "export_settings.json").exists())
            self.assertFalse((raiz / "export_settings.json").exists())
            self.assertEqual(json.loads((trabajo / "run.json").read_text()), especificacion)


if __name__ == "__main__":
    unittest.main()
