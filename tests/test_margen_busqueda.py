"""Límites de búsqueda y recuperación de saltos sin admitir coincidencias ambiguas."""

import copy
import unittest

import cv2
import numpy as np

from bisagra.detectores import calibrar_referencia, localizar, localizar_completa
from bisagra.perfiles import PREDETERMINADOS, validar_perfil


class SearchHaloTests(unittest.TestCase):
    def fixture(self, dark=False):
        g = np.full((600, 800), 0.04, np.float32)
        cv2.rectangle(g, (60, 260), (140, 380), 0.95, -1)
        referencia = {
            "id": "hole",
            "kind": "perforation",
            "polarity": "dark" if dark else "bright",
            "roi": [0.025, 1 / 3, 0.24, 0.8],
        }
        imagen = 1 - g if dark else g
        informacion, plantilla = calibrar_referencia(imagen, referencia)
        return imagen, informacion, plantilla

    def test_complete_hole_near_roi_edge_and_both_polarities(self):
        for dark in [False, True]:
            g, referencia, plantilla = self.fixture(dark)
            actual = cv2.warpAffine(
                g,
                np.float32([[1, 0, 2.25], [0, 1, -80.5]]),
                (800, 600),
                borderValue=1 if dark else 0,
            )
            anterior = localizar_completa(actual, plantilla, referencia, PREDETERMINADOS)
            self.assertFalse(anterior["valid"])
            new = localizar_completa(
                actual, plantilla, {**referencia, "search_halo": True}, PREDETERMINADOS
            )
            self.assertTrue(new["valid"], new)
            np.testing.assert_allclose(new["displacement"], [2.25, -80.5], atol=0.2)

    def test_ambiguity_and_blank_images_stay_rejected(self):
        g, referencia, plantilla = self.fixture()
        referencia.update(search_halo=True, search_roi=[0, 0, 0.24, 1])
        repeated = g.copy()
        cv2.rectangle(repeated, (60, 70), (140, 190), 0.95, -1)
        self.assertFalse(
            localizar_completa(repeated, plantilla, referencia, PREDETERMINADOS)["valid"]
        )
        self.assertFalse(
            localizar(np.full_like(g, 0.95), plantilla, referencia, PREDETERMINADOS)["valid"]
        )

    def test_halo_does_not_expand_allowed_physical_centers(self):
        g, referencia, plantilla = self.fixture()
        referencia["search_halo"] = True
        # The full hole is still visible, but its center lies outside the selected ROI.
        actual = cv2.warpAffine(g, np.float32([[1, 0, 0], [0, 1, -121]]), (800, 600))
        self.assertFalse(localizar(actual, plantilla, referencia, PREDETERMINADOS)["valid"])
        # A hole clipped by the actual sensor boundary is not a valid full template.
        clipped = cv2.warpAffine(g, np.float32([[1, 0, -65], [0, 1, 0]]), (800, 600))
        self.assertFalse(
            localizar_completa(clipped, plantilla, referencia, PREDETERMINADOS)["valid"]
        )

    def test_legacy_anchor_unchanged_and_option_validated(self):
        g, referencia, plantilla = self.fixture()
        antes = copy.deepcopy(referencia)
        anterior = localizar(g, plantilla, referencia, PREDETERMINADOS)
        explicit = localizar(g, plantilla, {**referencia, "search_halo": False}, PREDETERMINADOS)
        self.assertEqual(anterior, explicit)
        self.assertEqual(referencia, antes)
        with self.assertRaises(ValueError):
            validar_perfil(
                {"film_format": "super8", "anchors": [{**referencia, "search_halo": "yes"}]}
            )


if __name__ == "__main__":
    unittest.main()
