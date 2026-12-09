"""Meaningful synthetic checks: known transport vs independently moving scene."""

import json
import unittest

import cv2
import numpy as np

from herramientas.investigacion.inspeccionar_capturas import OUT, RAIZ, dump
from herramientas.investigacion.registro import estimate, matrix_full, perforation, warp


class RegistrationTests(unittest.TestCase):
    def setUp(self):
        self.perfil = json.loads(
            (RAIZ / "herramientas" / "investigacion" / "profiles.json").read_text()
        )["super8_local"]
        self.ref = np.zeros((760, 1014), np.float32) + 0.05
        cv2.rectangle(self.ref, (65, 290), (184, 449), 1.0, -1)
        rng = np.random.default_rng(381)
        self.ref[160:610, 240:900] = cv2.GaussianBlur(
            rng.uniform(0.08, 0.7, (450, 660)).astype(np.float32), (5, 5), 0
        )

    def test_known_transport_and_independent_scene(self):
        results = []
        for dx, dy in [(8, -6), (-4, 10), (0.75, -1.25)]:
            actual = self.ref.copy()
            actual[160:610, 240:900] = warp(actual[160:610, 240:900], (20, 0))
            actual = warp(actual, (dx, dy))
            e, _ = estimate(self.ref, actual, self.perfil)
            self.assertTrue(e["hybrid"]["valid"])
            error = float(np.linalg.norm(np.array(e["hybrid"]["correction"]) + [dx, dy]))
            self.assertLess(error, 0.6)
            self.assertGreater(
                np.linalg.norm(
                    np.array(e["content_phase"]["correction"]) - e["hybrid"]["correction"]
                ),
                10,
            )
            results.append(
                {
                    "transport": [dx, dy],
                    "scene_motion": [20, 0],
                    "error_analysis_px": error,
                    "estimates": e,
                }
            )
        dump(OUT / "synthetic_validation.json", results)

    def test_blank_and_clipped_rejected(self):
        self.assertFalse(perforation(np.zeros_like(self.ref), self.perfil)["valid"])
        self.assertFalse(perforation(warp(self.ref, (-80, 0)), self.perfil)["valid"])

    def test_full_resolution_coordinate_sign(self):
        m = np.array(matrix_full((-2.5, 3.25)))
        np.testing.assert_allclose(m @ [100, 200, 1], [90, 213, 1])


if __name__ == "__main__":
    unittest.main()
