"""Orden cronológico, referencia elegida y exportación de secuencias completas."""

import json
import shutil
import tempfile
import threading
import unittest
from pathlib import Path

import cv2
import numpy as np

from bisagra.entrada_salida import guardar_json_atomico, inventario
from bisagra.proceso import registros
from bisagra_escritorio import motor
from bisagra_escritorio.puente_resolve import escribir_completo


class FullSequenceTests(unittest.TestCase):
    def test_block_order_covers_both_sides_once(self):
        bloques = list(motor.bloques_referencia(7, 101, 51))
        self.assertEqual(bloques[0][1][0], 51)
        indices = [i for _, grupo in bloques for i in grupo]
        self.assertEqual(sorted(indices), list(range(7, 108)))
        self.assertEqual(len(indices), len(set(indices)))
        self.assertLess(
            next(j for j, (b, _) in enumerate(bloques) if b == 0),
            next(j for j, (b, _) in enumerate(bloques) if b == 3),
        )

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
    def test_whole_sequence_chosen_reference_and_chronological_preview(self):
        with tempfile.TemporaryDirectory() as d:
            raiz = Path(d) / "source"
            raiz.mkdir()
            imagen = np.full((600, 800), 2000, np.uint16)
            cv2.rectangle(imagen, (60, 220), (140, 340), 60000, -1)
            for i in range(70):
                desplazamiento = (i - 35) * 0.2
                fotograma = cv2.warpAffine(
                    imagen,
                    np.float32([[1, 0, desplazamiento], [0, 1, desplazamiento / 2]]),
                    (800, 600),
                )
                cv2.imwrite(str(raiz / f"{i:05d}.png"), fotograma)
            cancelacion = threading.Event()
            p = motor.detectar(
                raiz, 0, None, "super8", 2, lambda *a: None, cancelacion, indice_referencia=35
            )
            self.assertEqual(p["count"], 70)
            self.assertEqual(p["reference_index"], 35)
            salida = Path(d) / "job"
            hw = dict(ffmpeg=shutil.which("ffmpeg"), encoder="libx264")
            resultado = motor.ejecutar(p, [0], salida, 2, 18, hw, lambda *a: None, cancelacion)
            self.assertEqual([r["ordinal"] for r in resultado["rows"]], list(range(70)))
            self.assertEqual(
                [r["ordinal"] for r in registros(salida / "analysis")], list(range(70))
            )
            self.assertTrue(all(r["status"] == "accepted" for r in resultado["rows"]))
            np.testing.assert_allclose(
                resultado["rows"][35]["matrix_source_to_reference_original"], np.eye(3), atol=0.05
            )
            import subprocess

            comprobacion = json.loads(
                subprocess.check_output(
                    [
                        shutil.which("ffprobe"),
                        "-v",
                        "error",
                        "-count_frames",
                        "-show_streams",
                        "-of",
                        "json",
                        str(salida / "comparison.mp4"),
                    ]
                )
            )
            self.assertEqual(int(comprobacion["streams"][0]["nb_read_frames"]), 70)
            self.assertEqual(comprobacion["streams"][0]["avg_frame_rate"], "18/1")
            self.assertFalse((salida / "preview_parts").exists())

    def fixture(self, raiz, cantidad=3):
        fuente = raiz / "source"
        fuente.mkdir()
        trabajo = raiz / "job"
        trabajo.mkdir()
        for i in range(cantidad):
            (fuente / f"{i:05d}.dng").write_bytes(b"fixture")
        filas = [
            dict(
                ordinal=i,
                source=e,
                status="accepted",
                metadata={"original_shape": [3040, 4056]},
                matrix_source_to_reference_original=[[1, 0, i], [0, 1, -i], [0, 0, 1]],
            )
            for i, e in enumerate(inventario(fuente))
        ]
        especificacion = dict(
            run_hash="fixture",
            source_root=str(fuente),
            selection={"step": 1},
            calibration={"reference_meta": {"original_shape": [3040, 4056]}},
        )
        guardar_json_atomico(trabajo / "run.json", especificacion)
        guardar_json_atomico(trabajo / "progress.json", dict(complete=True, selected=cantidad))
        guardar_json_atomico(trabajo / "batch_000000.json", filas)
        return trabajo, filas

    def test_full_export_preserves_rejected_slots_explicitly(self):
        with tempfile.TemporaryDirectory() as d:
            raiz = Path(d)
            trabajo, filas = self.fixture(raiz)
            filas[1].update(status="review", matrix_source_to_reference_original=None)
            guardar_json_atomico(trabajo / "batch_000000.json", filas)
            with self.assertRaisesRegex(ValueError, "Sin corrección"):
                escribir_completo(trabajo, raiz / "stop.lua")
            resultado = escribir_completo(trabajo, raiz / "explicit.lua", rejected="uncorrected")
            manifiesto = json.loads(Path(resultado["manifest"]).read_text(encoding="utf-8"))
            self.assertEqual(resultado["frames"], 3)
            self.assertEqual(resultado["uncorrected"], 1)
            self.assertEqual([s["fusion_frame"] for s in manifiesto["samples"]], [0, 1, 2])
            self.assertEqual(manifiesto["samples"][1]["center"], [0.5, 0.5])
            self.assertFalse(manifiesto["samples"][1]["stabilized"])
            archivo_lua = Path(resultado["script"]).read_text(encoding="utf-8")
            self.assertIn("WRONG SOURCE", archivo_lua)
            self.assertIn("bisagra NOTICE", archivo_lua)
            self.assertNotIn("composition FPS differ", archivo_lua)
            self.assertIn("This preference is not the Resolve timeline rate", archivo_lua)
            self.assertIn("SetKeyFrames", archivo_lua)
            self.assertNotIn("iif(time", archivo_lua)

    def test_full_export_rejects_gaps_and_cancellation(self):
        with tempfile.TemporaryDirectory() as d:
            raiz = Path(d)
            trabajo, filas = self.fixture(raiz)
            filas[1]["ordinal"] = 4
            guardar_json_atomico(trabajo / "batch_000000.json", filas)
            with self.assertRaisesRegex(ValueError, "huecos"):
                escribir_completo(trabajo, raiz / "gap.lua")
            cancelacion = threading.Event()
            cancelacion.set()
            with self.assertRaises(InterruptedError):
                escribir_completo(trabajo, raiz / "cancel.lua", control=cancelacion)
            self.assertFalse((raiz / "cancel.lua").exists())


if __name__ == "__main__":
    unittest.main()
