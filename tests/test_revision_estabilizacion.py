"""Persistencia de medidas, revisión, pausa, reanudación y cierre de codificadores."""

import copy
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

from bisagra.entrada_salida import guardar_json_atomico, inventario
from bisagra_escritorio import estabilizacion, exportacion, motor, revision
from bisagra_escritorio.puente_resolve import escribir_completo


class EstabilizacionTests(unittest.TestCase):
    def propuesta(self, raiz, n=70):
        raiz.mkdir()
        imagen = np.full((600, 800), 0.04, np.float32)
        cv2.rectangle(imagen, (60, 220), (140, 340), 0.95, -1)
        for i in range(n):
            cv2.imwrite(str(raiz / f"{i:05d}.png"), np.uint16(imagen * 65535))
        return motor.detectar(
            raiz, 0, n, "super8", 2, lambda *a: None, threading.Event(), indice_referencia=n // 2
        )

    def test_changed_inventory_identifies_files_before_creating_job(self):
        for change, etiqueta in [
            ("removed", "Falta un original"),
            ("modified", "El original cambió"),
        ]:
            with self.subTest(change=change), tempfile.TemporaryDirectory() as d:
                raiz = Path(d)
                proposal = self.propuesta(raiz / "source", 4)
                nombre = "00000.png"
                ruta = raiz / "source" / nombre
                if change == "removed":
                    ruta.unlink()
                else:
                    with ruta.open("ab") as f:
                        f.write(b"changed")
                with self.assertRaises(ValueError) as error:
                    motor.ejecutar(
                        proposal,
                        [0],
                        raiz / "job",
                        2,
                        18,
                        {"ffmpeg": None, "encoder": "libx264"},
                        lambda *a: None,
                        estabilizacion.Control(),
                        crear_previsualizacion=False,
                    )
                self.assertIn(etiqueta, str(error.exception))
                self.assertIn(nombre, str(error.exception))
                self.assertFalse((raiz / "job").exists())

    def test_growing_capture_keeps_frozen_frames_through_pause_copy_and_export(self):
        with tempfile.TemporaryDirectory() as d:
            raiz = Path(d)
            fuente = raiz / "source"
            proposal = self.propuesta(fuente, 4)
            control = estabilizacion.Control()
            shutil.copyfile(fuente / "00000.png", fuente / "00004.png")

            def pause(*args):
                shutil.copyfile(fuente / "00000.png", fuente / "00005.png")
                control.pausa_solicitada.set()

            estado = motor.ejecutar(
                proposal,
                [0],
                raiz / "job",
                2,
                18,
                {"ffmpeg": None, "encoder": "libx264"},
                pause,
                control,
                crear_previsualizacion=False,
            )
            self.assertTrue(estado["paused"])
            self.assertEqual(estado["spec"]["source_files"], proposal["files"])
            self.assertEqual(estado["spec"]["selection"]["count"], 4)
            # Even an earlier-sorting addition must never shift the saved ordinals.
            shutil.copyfile(fuente / "00000.png", fuente / "-0001.png")
            terminada = estabilizacion.continuar_en_copia(
                raiz / "job", raiz / "copy", 2, lambda *a: None, estabilizacion.Control()
            )
            self.assertTrue(terminada["complete"])
            self.assertEqual(
                [r["source"]["name"] for r in terminada["rows"]],
                [e["name"] for e in proposal["files"]],
            )
            estabilizacion.continuar_trabajo(
                raiz / "job", 2, lambda *a: None, estabilizacion.Control()
            )
            escribir_completo(raiz / "job", raiz / "fusion.lua", rejected="uncorrected")
            with (fuente / "00000.png").open("ab") as f:
                f.write(b"changed")
            with self.assertRaisesRegex(ValueError, "00000.png"):
                estabilizacion.continuar_trabajo(
                    raiz / "job", 2, lambda *a: None, estabilizacion.Control()
                )

    def test_pause_snapshot_resume_without_reestimating_saved_rows(self):
        with tempfile.TemporaryDirectory() as d:
            raiz = Path(d)
            proposal = self.propuesta(raiz / "source")
            control = estabilizacion.Control()
            calls = []
            original = motor.analizar_fotograma

            def counted(args):
                calls.append(args[2])
                return original(args)

            def pause(n, texto):
                control.pausa_solicitada.set()

            with (
                patch.object(estabilizacion, "firma_estimacion", return_value="test-signature"),
                patch.object(motor, "analizar_fotograma", side_effect=counted),
            ):
                estado = motor.ejecutar(
                    proposal,
                    [0],
                    raiz / "job",
                    2,
                    18,
                    {"ffmpeg": None, "encoder": "libx264"},
                    pause,
                    control,
                    crear_previsualizacion=False,
                )
                self.assertTrue(estado["paused"])
                self.assertEqual(len(estado["rows"]), 1)
                guardado = {r["ordinal"]: copy.deepcopy(r) for r in estado["raw_rows"]}
                self.assertTrue(set(guardado) <= set(calls))
                calls.clear()
                congelado = estabilizacion.congelar_avance(raiz / "job", raiz / "advance")
                _, especificacion, filas = exportacion.cargar_analisis(congelado)
                self.assertEqual(len(filas), 1)
                self.assertTrue(especificacion["snapshot"]["partial_delivery"])
                self.assertEqual(especificacion["snapshot"]["parent_selected"], 70)
                run = raiz / "job" / "analysis"
                # Un cierre abrupto deja la marca, pero el sistema libera el cerrojo.
                codigo = "import os,sys; from bisagra_escritorio.estabilizacion import bloqueo_escritura; from pathlib import Path\nwith bloqueo_escritura(Path(sys.argv[1])): os._exit(0)"
                subprocess.run([sys.executable, "-B", "-c", codigo, str(run)], check=True)
                self.assertTrue((run / ".writer.lock").exists())
                (run / "batch_999999.json.tmp").write_text("{", encoding="utf-8")
                (run / "progress.json").write_text("{", encoding="utf-8")
                terminada = estabilizacion.continuar_trabajo(
                    raiz / "job", 2, lambda *a: None, estabilizacion.Control()
                )
                self.assertTrue(terminada["complete"])
                self.assertEqual(len(terminada["rows"]), 70)
                self.assertEqual(Path(terminada["job"]), raiz / "job")
                self.assertFalse((run / "batch_999999.json.tmp").exists())
                self.assertFalse((run / ".writer.lock").exists())
                self.assertEqual(set(calls), set(range(70)) - set(guardado))
                for r in terminada["raw_rows"]:
                    if r["ordinal"] in guardado:
                        self.assertEqual(r["matrix"], guardado[r["ordinal"]]["matrix"])

    def test_no_recupera_bloqueo_de_proceso_activo(self):
        with tempfile.TemporaryDirectory() as d:
            run = Path(d)
            marca = run / ".writer.lock"
            marca.write_text(
                json.dumps({"pid": os.getpid(), "token": "anterior"}), encoding="utf-8"
            )
            antes = marca.read_bytes()
            with self.assertRaisesRegex(ValueError, "sigue activo"):
                with estabilizacion.bloqueo_escritura(run):
                    self.fail("No debe entrar")
            self.assertEqual(marca.read_bytes(), antes)
            marca.unlink()
            with estabilizacion.bloqueo_escritura(run):
                codigo = "import sys; from pathlib import Path; from bisagra_escritorio.estabilizacion import bloqueo_escritura\ntry:\n with bloqueo_escritura(Path(sys.argv[1])): sys.exit(2)\nexcept ValueError: sys.exit(0)"
                subprocess.run([sys.executable, "-B", "-c", codigo, str(run)], check=True)
                self.assertTrue(marca.exists())

    def test_bloque_danado_detiene_reanudacion_sin_borrar_medidas(self):
        with tempfile.TemporaryDirectory() as d:
            raiz = Path(d)
            propuesta = self.propuesta(raiz / "source", 4)
            control = estabilizacion.Control()
            motor.ejecutar(
                propuesta,
                [0],
                raiz / "job",
                1,
                18,
                {"ffmpeg": None, "encoder": "libx264"},
                lambda *a: control.pausa_solicitada.set(),
                control,
                crear_previsualizacion=False,
            )
            run = raiz / "job" / "analysis"
            bloque = next(run.glob("batch_*.json"))
            bloque.write_text("{", encoding="utf-8")
            temporal = run / "progress.json.tmp"
            temporal.write_text("pendiente", encoding="utf-8")
            firma = estabilizacion.firma_estimacion()
            with (
                patch.object(estabilizacion, "firma_estimacion", return_value=firma),
                patch.object(
                    motor,
                    "analizar_fotograma",
                    side_effect=AssertionError("No debe recalcular medidas dañadas"),
                ),
            ):
                with self.assertRaisesRegex(ValueError, "medidas dañadas"):
                    estabilizacion.continuar_trabajo(
                        raiz / "job", 1, lambda *a: None, estabilizacion.Control()
                    )
            self.assertEqual(bloque.read_text(encoding="utf-8"), "{")
            self.assertTrue(temporal.exists())

    def test_encoder_failure_does_not_abort_or_invent_tracking(self):
        class BrokenVideo:
            def __init__(self, *a, **k):
                pass

            def write(self, par):
                pass

            def close(self, abort=False):
                if not abort:
                    raise RuntimeError("Simulated NVENC timeout")

        with tempfile.TemporaryDirectory() as d:
            raiz = Path(d)
            proposal = self.propuesta(raiz / "source")
            with patch.object(motor, "Video", BrokenVideo):
                terminada = motor.ejecutar(
                    proposal,
                    [0],
                    raiz / "job",
                    2,
                    18,
                    {"ffmpeg": "fake", "encoder": "h264_nvenc"},
                    lambda *a: None,
                    estabilizacion.Control(),
                )
            self.assertTrue(terminada["complete"])
            self.assertEqual(len(terminada["raw_rows"]), 70)
            self.assertEqual(terminada["progress"]["preview_state"], "failed")
            self.assertFalse(terminada["preview_available"])
            self.assertTrue(all(r["status"] == "accepted" for r in terminada["raw_rows"]))
            self.assertFalse((raiz / "job" / "analysis" / ".writer.lock").exists())

    def test_analysis_only_skips_rendering_and_checkpoint_signature(self):
        with tempfile.TemporaryDirectory() as d:
            raiz = Path(d)
            proposal = self.propuesta(raiz / "source", 4)
            with patch.object(
                motor, "par_comparativo", side_effect=AssertionError("preview must be optional")
            ):
                terminada = motor.ejecutar(
                    proposal,
                    [0],
                    raiz / "job",
                    2,
                    18,
                    {"ffmpeg": None, "encoder": "libx264"},
                    lambda *a: None,
                    estabilizacion.Control(),
                    crear_previsualizacion=False,
                )
            self.assertTrue(terminada["complete"])
            self.assertFalse(terminada["preview_available"])
            with patch.object(estabilizacion, "firma_estimacion", return_value="changed"):
                with self.assertRaisesRegex(ValueError, "Cambió el motor"):
                    estabilizacion.continuar_trabajo(
                        raiz / "job", 2, lambda *a: None, estabilizacion.Control()
                    )

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
    def test_cpu_preview_reuses_saved_matrices(self):
        with tempfile.TemporaryDirectory() as d:
            raiz = Path(d)
            proposal = self.propuesta(raiz / "source", 8)
            motor.ejecutar(
                proposal,
                [0],
                raiz / "job",
                2,
                18,
                {"ffmpeg": None, "encoder": "h264_nvenc"},
                lambda *a: None,
                estabilizacion.Control(),
                crear_previsualizacion=False,
                previsualizacion_en_vivo=True,
            )
            antes = (raiz / "job" / "analysis" / "batch_000000.json").read_bytes()
            with (
                patch.object(
                    motor,
                    "analizar_fotograma",
                    side_effect=AssertionError("No re-estimation allowed"),
                ),
                patch.object(
                    motor,
                    "leer_verificado",
                    side_effect=AssertionError("Use cached previews instead of RAW decoding"),
                ),
            ):
                terminada = estabilizacion.preparar_video(
                    raiz / "job", "libx264", lambda *a: None, estabilizacion.Control()
                )
            self.assertTrue(terminada["preview_available"])
            self.assertEqual((raiz / "job" / "analysis" / "batch_000000.json").read_bytes(), antes)
            self.assertEqual(
                json.loads((raiz / "job" / "preview.json").read_text())["encoder"], "libx264"
            )
            revision.guardar_decision(
                raiz / "job", terminada["raw_rows"][0], "keep", "Test updated review"
            )
            self.assertFalse(estabilizacion.abrir_estado(raiz / "job")["preview_available"])


class EncoderWatchdogTests(unittest.TestCase):
    class Process:
        def __init__(self):
            self.dead = threading.Event()
            self.stdin = io.BytesIO()
            self.returncode = None

        def poll(self):
            return self.returncode

        def kill(self):
            self.returncode = -9
            self.dead.set()

        def terminate(self):
            self.kill()

        def wait(self, timeout=None):
            if not self.dead.wait(timeout):
                raise subprocess.TimeoutExpired(["fake-encoder"], timeout)
            return self.returncode

    def test_timeout_and_cancellation_cleanup_encoder(self):
        with tempfile.TemporaryDirectory() as d:
            for cancelled in [False, True]:
                p = self.Process()
                control = estabilizacion.Control()
                with patch.object(motor.subprocess, "Popen", return_value=p):
                    v = motor.Video(
                        Path(d) / f"{cancelled}.mp4",
                        (8, 8, 3),
                        18,
                        {"ffmpeg": "fake", "encoder": "h264_nvenc"},
                        control=control,
                        timeout=0.2,
                    )
                    if cancelled:
                        control.set()
                    with self.assertRaises(InterruptedError if cancelled else RuntimeError):
                        v.close()
                self.assertTrue(p.dead.is_set())
                self.assertTrue(v.log.closed)
                self.assertFalse(v.watchdog.is_alive())

    def test_watchdog_unblocks_a_blocked_input_pipe(self):
        with tempfile.TemporaryDirectory() as d:
            p = self.Process()

            class Pipe(io.BytesIO):
                def write(self, datos):
                    p.dead.wait(2)
                    raise BrokenPipeError()

            p.stdin = Pipe()
            with patch.object(motor.subprocess, "Popen", return_value=p):
                v = motor.Video(
                    Path(d) / "blocked.mp4",
                    (8, 8, 3),
                    18,
                    {"ffmpeg": "fake", "encoder": "h264_nvenc"},
                    timeout=0.1,
                )
                instante = time.monotonic()
                with self.assertRaises(RuntimeError):
                    v.write(np.zeros((8, 8, 3), np.uint8))
                self.assertLess(time.monotonic() - instante, 1)
                v.close(abort=True)
            self.assertTrue(v.log.closed)


class ReviewTests(unittest.TestCase):
    def fixture(self, raiz):
        fuente = raiz / "source"
        fuente.mkdir()
        trabajo = raiz / "job"
        trabajo.mkdir()
        for i in range(3):
            (fuente / f"{i:05d}.dng").write_bytes(b"fixture")
        metadatos = {
            "original_shape": [240, 320],
            "analysis_shape": [240, 320],
            "analysis_to_original": np.eye(3).tolist(),
        }
        filas = [
            dict(
                ordinal=i,
                source=e,
                status="accepted" if i != 1 else "review",
                reason="physical_consensus" if i != 1 else "no_physical_reference",
                warnings=["large_physical_jump_verify_segment"] if i == 0 else [],
                metadata=metadatos,
                matrix=np.eye(3).tolist() if i != 1 else None,
                matrix_source_to_reference_original=np.eye(3).tolist() if i != 1 else None,
            )
            for i, e in enumerate(inventario(fuente))
        ]
        especificacion = {
            "run_hash": "review-test",
            "source_root": str(fuente),
            "selection": {"start": 0, "count": 3, "step": 1},
            "calibration": {"reference_meta": metadatos},
            "execution": {"preview_fps": 18},
        }
        guardar_json_atomico(trabajo / "run.json", especificacion)
        guardar_json_atomico(
            trabajo / "progress.json", {"complete": True, "processed": 3, "selected": 3}
        )
        guardar_json_atomico(trabajo / "batch_000000.json", filas)
        return trabajo, especificacion, filas

    def test_live_temporal_warnings_and_decisions_do_not_rewrite_measurements(self):
        from bisagra.perfiles import PREDETERMINADOS

        with tempfile.TemporaryDirectory() as d:
            trabajo, especificacion, filas = self.fixture(Path(d))
            especificacion["calibration"]["profile"] = {"settings": dict(PREDETERMINADOS)}
            for i, fila in enumerate(filas):
                fila["status"] = "accepted"
                fila["warnings"] = []
                matriz = np.eye(3)
                matriz[0, 2] = i * 100
                fila["matrix"] = matriz.tolist()
                fila["matrix_source_to_reference_original"] = matriz.tolist()
            guardar_json_atomico(trabajo / "run.json", especificacion)
            guardar_json_atomico(trabajo / "batch_000000.json", filas)
            antes = (trabajo / "batch_000000.json").read_bytes()
            cache = {}
            estado = estabilizacion.abrir_estado(trabajo, cache)
            self.assertTrue(revision.necesita_revision(estado["rows"][1]))
            self.assertEqual(estado["raw_rows"][1]["warnings"], [])
            revision.guardar_decision(trabajo, filas[1], "approve", "Checked physical reference")
            self.assertFalse(
                revision.necesita_revision(estabilizacion.abrir_estado(trabajo, cache)["rows"][1])
            )
            revision.guardar_decision(trabajo, filas[1], "pending", "Restore automatic warning")
            self.assertTrue(
                revision.necesita_revision(estabilizacion.abrir_estado(trabajo, cache)["rows"][1])
            )
            self.assertEqual((trabajo / "batch_000000.json").read_bytes(), antes)

    def test_explicit_review_actions_history_and_immutable_estimates(self):
        with tempfile.TemporaryDirectory() as d:
            trabajo, especificacion, filas = self.fixture(Path(d))
            antes = (trabajo / "batch_000000.json").read_bytes()
            with self.assertRaisesRegex(ValueError, "No hay"):
                revision.guardar_decision(
                    trabajo, filas[1], "approve", "Cannot approve missing matrix"
                )
            revision.guardar_decision(trabajo, filas[0], "approve", "Physical reference checked")
            m = np.eye(3)
            m[:2, 2] = [3, -4]
            revision.guardar_decision(trabajo, filas[1], "manual", "Aligned perforation", m)
            efectiva = revision.aplicar_decisiones(trabajo, especificacion, filas)
            self.assertFalse(revision.necesita_revision(efectiva[0]))
            self.assertEqual(efectiva[1]["status"], "accepted")
            np.testing.assert_array_equal(
                exportacion.matriz_efectiva(efectiva[1], {"rejected": "stop"}), m
            )
            revision.guardar_decision(trabajo, filas[1], "keep", "Preserve original position")
            efectiva = revision.aplicar_decisiones(trabajo, especificacion, filas)
            np.testing.assert_array_equal(
                exportacion.matriz_efectiva(efectiva[1], {"rejected": "stop"}), np.eye(3)
            )
            self.assertIsNone(efectiva[1]["matrix"])
            revision.guardar_decision(trabajo, filas[1], "exclude", "Irrecoverable frame")
            efectiva = revision.aplicar_decisiones(trabajo, especificacion, filas)
            self.assertEqual(len(revision.filas_entrega(efectiva)), 2)
            with self.assertRaisesRegex(ValueError, "Transform no puede cortar"):
                escribir_completo(trabajo, Path(d) / "fusion.lua")
            revision.guardar_decision(trabajo, filas[1], "pending", "Needs another look")
            self.assertTrue(
                revision.necesita_revision(
                    revision.aplicar_decisiones(trabajo, especificacion, filas)[1]
                )
            )
            self.assertEqual((trabajo / "batch_000000.json").read_bytes(), antes)
            self.assertEqual(
                len(json.loads((trabajo / "review_decisions.json").read_text())["history"]), 5
            )

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
    def test_video_exclusion_changes_duration_and_records_source_mapping(self):
        with tempfile.TemporaryDirectory() as d:
            raiz = Path(d)
            trabajo, especificacion, filas = self.fixture(raiz)
            revision.guardar_decision(
                trabajo, filas[1], "exclude", "Irrecoverable, remove from video"
            )
            ajustes = exportacion.ajustes_iniciales(trabajo)
            ajustes["preset"] = "h264"
            with (
                patch.object(exportacion, "inspeccionar_dng", return_value={"shape": [240, 320]}),
                patch.object(
                    exportacion, "dibujar_imagen", return_value=np.zeros((240, 320, 3), np.uint16)
                ),
            ):
                resultado = exportacion.exportar_video(trabajo, raiz / "delivery.mp4", ajustes)
            manifiesto = json.loads(Path(resultado["manifest"]).read_text(encoding="utf-8"))
            self.assertEqual(int(manifiesto["verification"]["streams"][0]["nb_read_frames"]), 2)
            self.assertEqual([r["ordinal"] for r in manifiesto["source_mapping"]], [0, 2])
            self.assertEqual(manifiesto["excluded"][0]["ordinal"], 1)


if __name__ == "__main__":
    unittest.main()
