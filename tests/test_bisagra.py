"""Generalization checks use generated geometry, not fitted scan measurements."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

from bisagra.detectores import calibrar_referencia, localizar
from bisagra.geometria import a_original, ajustar_geometria
from bisagra.perfiles import PREDETERMINADOS
from bisagra.proceso import analizar, calibrar, registros
from bisagra.representacion import representacion
from bisagra.revision import guardar_correccion


class GeneralRegistration(unittest.TestCase):
    def observation(self, p, q):
        return {
            "valid": True,
            "current_center": list(p),
            "reference_center": list(q),
            "quality": 0.98,
        }

    def test_format_independent_hole_geometries(self):
        # Different shapes and positions, including central and opposite-side ROIs.
        variants = [
            ("8mm", (90, 300, 90, 70), (0, 0.15, 0.3, 0.85)),
            ("super8", (70, 300, 70, 100), (0, 0.15, 0.3, 0.85)),
            ("9.5mm", (440, 60, 120, 55), (0.25, 0, 0.75, 0.25)),
            ("16mm", (820, 260, 90, 90), (0.7, 0.15, 1, 0.85)),
            ("35mm", (80, 130, 100, 75), (0, 0, 0.3, 0.4)),
        ]
        for nombre, (x, y, w, h), zona in variants:
            with self.subTest(format=nombre):
                g = np.zeros((800, 1000), np.float32) + 0.05
                cv2.rectangle(g, (x, y), (x + w, y + h), 0.95, -1)
                g = cv2.GaussianBlur(g, (5, 5), 0.8)
                referencia, patch = calibrar_referencia(g, {"id": nombre, "roi": zona})
                shifted = cv2.warpAffine(g, np.float32([[1, 0, 7.4], [0, 1, -4.6]]), (1000, 800))
                observation = localizar(shifted, patch, referencia, PREDETERMINADOS)
                self.assertTrue(observation["valid"], observation)
                resultado = ajustar_geometria([observation], g.shape, PREDETERMINADOS)
                self.assertEqual(resultado["status"], "accepted")
                np.testing.assert_allclose(
                    np.array(resultado["matrix"])[:2, 2], [-7.4, 4.6], atol=0.3
                )

    def test_missing_and_repeated_holes_are_not_guessed(self):
        g = np.zeros((800, 1000), np.float32)
        cv2.rectangle(g, (80, 200), (160, 300), 1.0, -1)
        referencia, patch = calibrar_referencia(g, {"id": "hole", "roi": [0, 0, 0.3, 1]})
        self.assertFalse(localizar(np.zeros_like(g), patch, referencia, PREDETERMINADOS)["valid"])
        cv2.rectangle(g, (80, 500), (160, 600), 1.0, -1)
        with self.assertRaises(ValueError):
            calibrar_referencia(g, {"id": "ambiguous", "roi": [0, 0, 0.3, 1]})
        self.assertFalse(localizar(g, patch, referencia, PREDETERMINADOS)["valid"])

    def test_dark_polarity_exposure_and_local_damage(self):
        g = np.ones((800, 1000), np.float32) * 0.9
        cv2.rectangle(g, (80, 250), (170, 370), 0.05, -1)
        referencia, patch = calibrar_referencia(
            g, {"id": "inverted", "roi": [0, 0.1, 0.3, 0.8], "polarity": "dark"}
        )
        moved = cv2.warpAffine(g, np.float32([[1, 0, 9], [0, 1, 5]]), (1000, 800), borderValue=0.9)
        moved = moved * 0.65 + 0.12
        cv2.circle(moved, (95, 267), 3, 0.7, -1)
        observation = localizar(moved, patch, referencia, PREDETERMINADOS)
        self.assertTrue(observation["valid"], observation)
        np.testing.assert_allclose(observation["displacement"], [9, 5], atol=0.5)

    def test_rotation_requires_widely_separated_consensus(self):
        referencia = np.array([[100.0, 100.0], [800, 100], [100, 650], [800, 650]])
        angulo = np.radians(0.7)
        R = np.array([[np.cos(angulo), -np.sin(angulo)], [np.sin(angulo), np.cos(angulo)]])
        actual = referencia @ R.T + [12, -8]
        obs = [self.observation(p, q) for p, q in zip(actual, referencia)]
        resultado = ajustar_geometria(obs, (800, 1000), {**PREDETERMINADOS, "model": "rigid-auto"})
        self.assertEqual(resultado["model"], "rigid")
        M = np.array(resultado["matrix"])
        np.testing.assert_allclose(actual @ M[:2, :2].T + M[:2, 2], referencia, atol=1e-5)
        single = ajustar_geometria(obs[:1], (800, 1000), {**PREDETERMINADOS, "model": "rigid-auto"})
        self.assertEqual(single["model"], "translation")
        np.testing.assert_array_equal(np.array(single["matrix"])[:2, :2], np.eye(2))

    def test_detect_and_correct_multiple_rotated_holes(self):
        g = np.zeros((800, 1000), np.float32) + 0.05
        boxes = [(80, 100, 80, 90), (800, 100, 80, 90), (80, 600, 80, 90)]
        rois = [[0, 0, 0.3, 0.4], [0.7, 0, 1, 0.4], [0, 0.6, 0.3, 1]]
        for x, y, w, h in boxes:
            cv2.rectangle(g, (x, y), (x + w, y + h), 0.95, -1)
        rng = np.random.default_rng(41)
        g[250:500, 350:650] = rng.uniform(0.1, 0.7, (250, 300))
        matriz = cv2.getRotationMatrix2D((500, 400), 0.6, 1)
        matriz[:, 2] += [12, -8]
        actual = cv2.warpAffine(g, matriz, (1000, 800))
        # Independent scene movement must not alter physical registro.
        actual[280:480, 380:620] = rng.uniform(0.1, 0.7, (200, 240))
        observaciones = []
        for i, zona in enumerate(rois):
            referencia, plantilla = calibrar_referencia(g, {"id": str(i), "roi": zona})
            observaciones.append(localizar(actual, plantilla, referencia, PREDETERMINADOS))
        self.assertTrue(all(o["valid"] for o in observaciones), observaciones)
        resultado = ajustar_geometria(
            observaciones, g.shape, {**PREDETERMINADOS, "model": "rigid-auto"}
        )
        self.assertEqual(resultado["model"], "rigid")
        combined = np.array(resultado["matrix"]) @ np.vstack([matriz, [0, 0, 1]])
        probes = np.array([[100, 150, 1], [840, 150, 1], [100, 650, 1]])
        self.assertLess(np.max(np.linalg.norm((probes @ combined.T - probes)[:, :2], axis=1)), 0.4)

    def test_outlier_and_disagreement(self):
        obs = [
            self.observation([10, 10], [15, 8]),
            self.observation([500, 10], [505, 8]),
            self.observation([900, 100], [940, 160]),
        ]
        r = ajustar_geometria(obs, (800, 1000), PREDETERMINADOS)
        self.assertEqual(r["status"], "accepted")
        self.assertEqual(len(r["inlier_anchors"]), 2)
        np.testing.assert_allclose(np.array(r["matrix"])[:2, 2], [5, -2])
        self.assertEqual(
            ajustar_geometria([obs[0], obs[2]], (800, 1000), PREDETERMINADOS)["status"], "review"
        )

    def test_pixel_center_conjugation(self):
        S = np.array([[4, 0, 1.5], [0, 4, 1.5], [0, 0, 1.0]])
        M = np.array([[0, -1, 100], [1, 0, 20], [0, 0, 1.0]])
        completo = np.array(
            a_original(
                M, {"analysis_to_original": S.tolist()}, {"analysis_to_original": S.tolist()}
            )
        )
        p = np.array([30, 40, 1])
        np.testing.assert_allclose(completo @ (S @ p), S @ (M @ p))

    def test_pipeline_resume_source_guards_and_render_bits(self):
        with tempfile.TemporaryDirectory() as directory:
            d = Path(directory)
            fuente = d / "source"
            fuente.mkdir()
            g = np.zeros((800, 1000), np.uint16) + 2000
            cv2.rectangle(g, (90, 300), (180, 400), 60000, -1)
            for i in range(3):
                cv2.imwrite(
                    str(fuente / f"{i:05d}.png"),
                    cv2.warpAffine(g, np.float32([[1, 0, i * 3], [0, 1, -i * 2]]), (1000, 800)),
                )
            perfil = {
                "film_format": "custom",
                "anchors": [{"id": "hole", "roi": [0, 0.1, 0.3, 0.9]}],
            }
            calibrar(fuente / "00000.png", perfil, d / "calibration")
            antes = [p.read_bytes() for p in sorted(fuente.iterdir())]
            primero = analizar(fuente, d / "calibration", d / "run")
            again = analizar(fuente, d / "calibration", d / "run", reanudar=True)
            self.assertEqual(primero, again)
            self.assertEqual(primero["accepted"], 3)
            resultado = representacion(d / "run", d / "render", "png16", 1)
            self.assertEqual(resultado["rendered"], 1)
            imagen = cv2.imread(str(next((d / "render").glob("*.png"))), cv2.IMREAD_UNCHANGED)
            self.assertEqual(imagen.dtype, np.uint16)
            guardar_correccion(
                d / "run",
                d / "overrides.json",
                "00000.png",
                [[1, 0, 2], [0, 1, 3], [0, 0, 1]],
                "Synthetic reviewed control",
            )
            manual = representacion(
                d / "run", d / "render_manual", "png16", 1, d / "overrides.json"
            )
            self.assertEqual(manual["rendered"], 1)
            manifiesto = json.loads((d / "render_manual" / "render_manifest.json").read_text())
            self.assertEqual(
                manifiesto["registros"][0]["manual_review"]["reason"], "Synthetic reviewed control"
            )
            with self.assertRaises(ValueError):
                guardar_correccion(
                    d / "run", d / "overrides.json", "missing.png", np.eye(3), "No such frame"
                )
            with self.assertRaises(ValueError):
                guardar_correccion(
                    d / "run",
                    d / "overrides.json",
                    "00000.png",
                    [[2, 0, 0], [0, 2, 0], [0, 0, 1]],
                    "Unjustified scale",
                )
            with patch(
                "bisagra.proceso.diagnostico_contenido", side_effect=ValueError("diagnostic failed")
            ):
                analizar(fuente, d / "calibration", d / "run_failure", cantidad=1)
            fallida = list(registros(d / "run_failure"))[0]
            self.assertEqual(fallida["status"], "review")
            self.assertIsNone(fallida["matrix_source_to_reference_original"])
            self.assertEqual(antes, [p.read_bytes() for p in sorted(fuente.iterdir())])
            with self.assertRaises(ValueError):
                analizar(fuente, d / "calibration", fuente / "bad")
            with self.assertRaises(ValueError):
                analizar(fuente, d / "calibration", d / "run", cantidad=1, reanudar=True)
            with (fuente / "00001.png").open("ab") as f:
                f.write(b"changed")
            with self.assertRaises(ValueError):
                analizar(fuente, d / "calibration", d / "run", reanudar=True)


if __name__ == "__main__":
    unittest.main()
