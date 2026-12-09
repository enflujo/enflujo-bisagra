"""Refinamiento del contorno sin alterar la validez ni la identidad de la semilla."""

import unittest
from unittest.mock import patch

import cv2
import numpy as np

from bisagra.contorno_perforacion import mascara_contorno
from bisagra.detectores import (
    calibrar_referencia,
    localizar,
    localizar_parte_fisica,
    preparar_referencia,
)
from bisagra.perfiles import PREDETERMINADOS


class ContornoPerforacionTests(unittest.TestCase):
    def caso(self):
        g = np.full((500, 700), 0.08, np.float32)
        g[:160, :100] = 0.94
        a, t = calibrar_referencia(
            g, {"id": "esquina", "roi": [0, 0, 0.3, 0.5], "search_halo": True}
        )
        actual = cv2.warpAffine(
            g, np.float32([[1, 0, 2.5], [0, 1, -1.75]]), (700, 500), borderValue=0.08
        )
        return g, a, t, actual

    def semilla(self, a, t, actual):
        x, y, _, _ = a["box"]
        sx, sy, sw, sh = a["seed_box"]
        return localizar_parte_fisica(
            actual,
            t[sy - y : sy - y + sh, sx - x : sx - x + sw],
            {**a, "box": a["seed_box"], "center": [sx + sw / 2, sy + sh / 2]},
            PREDETERMINADOS,
        )

    def test_contorno_ampliado_conserva_esquina_y_usa_ambas_ramas_del_borde(self):
        g, a, t, actual = self.caso()
        x, y, w, h = a["box"]
        sx, sy, sw, sh = a["seed_box"]
        self.assertLess(x, sx)
        self.assertLess(y, sy)
        self.assertGreater(w * h, sw * sh)
        m = mascara_contorno(t, a, (x, y), g.shape)
        # Both long physical edge branches outside the compact seed contribute.
        self.assertTrue(m[: sy - y, 90 - x : 105 - x].any())
        self.assertTrue(m[150 - y : 165 - y, : sx - x].any())
        self.assertFalse(m[15:45, 15:45].any())
        o = localizar(
            actual, t, preparar_referencia(t, a), {**PREDETERMINADOS, "model": "physical-auto"}
        )
        self.assertTrue(o["valid"], o)
        self.assertTrue(o["contour_refinement"]["applied"], o)
        np.testing.assert_allclose(o["displacement"], [2.5, -1.75], atol=0.08)
        self.assertFalse(o["rotation_eligible"])
        self.assertEqual(len(o["landmarks"]), 1)

    def test_ecc_fallido_conserva_exactamente_la_medida_compacta(self):
        g, a, t, actual = self.caso()
        seed = self.semilla(a, t, actual)
        with patch(
            "cv2.findTransformECCWithMask", side_effect=cv2.error("simulated masked ECC failure")
        ):
            o = localizar(actual, t, a, PREDETERMINADOS)
        self.assertTrue(o["valid"])
        self.assertFalse(o["contour_refinement"]["applied"])
        np.testing.assert_array_equal(o["displacement"], seed["displacement"])
        np.testing.assert_allclose(
            np.array(o["current_center"]) - o["reference_center"], seed["displacement"], atol=1e-10
        )

    def test_ampliacion_incompatible_no_sustituye_una_esquina_valida(self):
        g, a, t, actual = self.caso()
        seed = self.semilla(a, t, actual)

        def desplazamiento_falso(*args):
            # High correlation and perfect closure still cannot override a
            # contradictory compact seed.
            inicial = args[4]
            m = inicial.copy()
            m[:, 2] += np.array([4.0, 0.0])
            return 0.999, m

        with patch("cv2.findTransformECCWithMask", side_effect=desplazamiento_falso):
            o = localizar(actual, t, a, PREDETERMINADOS)
        self.assertTrue(o["valid"])
        self.assertFalse(o["contour_refinement"]["applied"])
        np.testing.assert_array_equal(o["displacement"], seed["displacement"])

    def test_semilla_invalida_no_se_convierte_en_deteccion_por_la_ampliacion(self):
        g, a, t, actual = self.caso()
        with patch(
            "cv2.findTransformECCWithMask", side_effect=AssertionError("No valid compact seed")
        ):
            o = localizar(np.full_like(g, 0.5), t, a, PREDETERMINADOS)
        self.assertFalse(o["valid"])
        self.assertFalse(o["contour_refinement"]["applied"])

    def test_perforaciones_completas_y_un_solo_borde_no_usan_el_nuevo_ajuste(self):
        for bounds in [
            (40, 180, 140, 300),
            (-40, 180, 100, 300),
            (600, 180, 740, 300),
            (280, -40, 400, 100),
            (280, 400, 400, 540),
        ]:
            with self.subTest(bounds=bounds):
                g = np.full((500, 700), 0.08, np.float32)
                cv2.rectangle(g, bounds[:2], bounds[2:], 0.94, -1)
                a, t = calibrar_referencia(
                    g, {"id": "legacy", "roi": [0, 0, 1, 1], "search_halo": True}
                )
                self.assertNotIn("contour_refinement_schema", a)
                with patch(
                    "bisagra.contorno_perforacion.localizar_con_contorno",
                    side_effect=AssertionError("Legacy route changed"),
                ):
                    o = localizar(
                        g,
                        t,
                        preparar_referencia(t, a),
                        {**PREDETERMINADOS, "model": "physical-auto"},
                    )
                self.assertTrue(o["valid"])
                self.assertNotIn("contour_refinement", o)

    def test_calibraciones_anteriores_de_esquina_conservan_su_ruta(self):
        g, a, t, actual = self.caso()
        x, y, w, h = a["box"]
        sx, sy, sw, sh = a.pop("seed_box")
        a.pop("contour_refinement_schema")
        a.update(box=[sx, sy, sw, sh], center=[sx + sw / 2, sy + sh / 2])
        t = t[sy - y : sy - y + sh, sx - x : sx - x + sw].copy()
        with patch(
            "bisagra.contorno_perforacion.localizar_con_contorno",
            side_effect=AssertionError("Old corner route changed"),
        ):
            o = localizar(actual, t, a, PREDETERMINADOS)
        self.assertTrue(o["valid"])
        np.testing.assert_allclose(o["displacement"], [2.5, -1.75], atol=0.2)


if __name__ == "__main__":
    unittest.main()
