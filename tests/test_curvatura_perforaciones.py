"""Contornos con distinta curvatura, sin atribuirles dimensiones normativas."""

import unittest

import cv2
import numpy as np

from bisagra.detectores import calibrar_referencia, localizar, preparar_referencia
from bisagra.perfiles import PREDETERMINADOS


class CurvaturaPerforacionesTests(unittest.TestCase):
    def imagen(self, ancho, alto, radio, parcial):
        g = np.full((600, 800), 0.08, np.float32)
        x, y = (30 - ancho if parcial else 100), 250
        cv2.rectangle(g, (x + radio, y), (x + ancho - radio - 1, y + alto - 1), 0.94, -1)
        cv2.rectangle(g, (x, y + radio), (x + ancho - 1, y + alto - radio - 1), 0.94, -1)
        if radio:
            for cx in (x + radio, x + ancho - radio - 1):
                for cy in (y + radio, y + alto - radio - 1):
                    cv2.circle(g, (cx, cy), radio, 0.94, -1)
        return cv2.GaussianBlur(g, (5, 5), 0.8)

    def test_curvas_y_proporciones_conservan_medicion_completa_y_parcial(self):
        # Proporciones variadas y radios independientes de la etiqueta de formato.
        # No son modelos nominales de 8, Super 8, 9,5, 16 o 35 mm.
        for ancho, alto in ((100, 80), (70, 110), (90, 90), (120, 55)):
            for radio in (0, 6, 18, 24):
                for parcial in (False, True):
                    base = self.imagen(ancho, alto, radio, parcial)
                    for giro in range(4):
                        for oscura in (False, True):
                            with self.subTest(
                                tamano=(ancho, alto),
                                radio=radio,
                                parcial=parcial,
                                giro=giro,
                                oscura=oscura,
                            ):
                                g = np.ascontiguousarray(
                                    np.rot90(1 - base if oscura else base, giro)
                                )
                                a, t = calibrar_referencia(
                                    g,
                                    {
                                        "id": "curva",
                                        "roi": [0, 0, 1, 1],
                                        "search_halo": True,
                                        "polarity": "dark" if oscura else "bright",
                                    },
                                )
                                self.assertEqual(bool(a.get("partial_calibration")), parcial)
                                H, W = g.shape
                                actual = cv2.warpAffine(
                                    g,
                                    np.float32([[1, 0, 2.25], [0, 1, -1.5]]),
                                    (W, H),
                                    borderMode=cv2.BORDER_REPLICATE,
                                )
                                for referencia in (a, preparar_referencia(t, a)):
                                    o = localizar(actual, t, referencia, PREDETERMINADOS)
                                    self.assertTrue(o["valid"], o)
                                    np.testing.assert_allclose(
                                        o["displacement"], [2.25, -1.5], atol=0.2
                                    )


if __name__ == "__main__":
    unittest.main()
