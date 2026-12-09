"""Calibración y localización de perforaciones cortadas por dos bordes del sensor."""

import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

from bisagra.detectores import calibrar_referencia, lados_ancla, localizar, preparar_referencia
from bisagra.geometria import ajustar_geometria
from bisagra.perfiles import PREDETERMINADOS
from bisagra.proceso import calibrar, cargar_calibracion
from bisagra_escritorio.motor import candidatas
from bisagra_escritorio.rotacion_densa import mascara_borde, medir_orientacion


class EsquinasSensorTests(unittest.TestCase):
    def imagen(self):
        g = np.full((600, 800), 0.08, np.float32)
        g[:130, :100] = 0.94
        g[-160:, :100] = 0.94
        return g

    def test_dos_perforaciones_en_las_cuatro_orientaciones_y_polaridades(self):
        for giro in range(4):
            for oscura in (False, True):
                with self.subTest(giro=giro, oscura=oscura):
                    g = np.ascontiguousarray(
                        np.rot90(1 - self.imagen() if oscura else self.imagen(), giro)
                    )
                    propuestas = candidatas(g, "8mm")
                    self.assertEqual(len(propuestas), 2)
                    H, W = g.shape
                    actual = cv2.warpAffine(
                        g,
                        np.float32([[1, 0, 2.5], [0, 1, -1.75]]),
                        (W, H),
                        borderValue=0.92 if oscura else 0.08,
                    )
                    observaciones = []
                    for _, a, t in propuestas:
                        self.assertEqual(len(lados_ancla(a)), 2)
                        self.assertEqual(len(a["visible_corners"]), 1)
                        self.assertTrue(a["partial_calibration"])
                        self.assertIsNone(a["clipped_side"])
                        x, y, w, h = a["box"]
                        self.assertGreaterEqual(min(x, y, W - x - w, H - y - h), 3)
                        preparado = preparar_referencia(t, a)
                        self.assertEqual(len(preparado["_prepared_parts"]), 1)
                        for ancla in (a, preparado):
                            o = localizar(
                                actual, t, ancla, {**PREDETERMINADOS, "model": "physical-auto"}
                            )
                            self.assertTrue(o["valid"], o)
                            self.assertFalse(o["rotation_eligible"])
                            np.testing.assert_allclose(o["displacement"], [2.5, -1.75], atol=0.2)
                        observaciones.append(o)
                        self.assertFalse(
                            localizar(np.full_like(g, 0.5), t, preparado, PREDETERMINADOS)["valid"]
                        )
                    r = ajustar_geometria(
                        observaciones, g.shape, {**PREDETERMINADOS, "model": "physical-auto"}
                    )
                    self.assertEqual(r["status"], "accepted")
                    self.assertEqual(r["model"], "translation")
                    np.testing.assert_allclose(np.array(r["matrix"])[:2, 2], [-2.5, 1.75], atol=0.2)

    def test_no_usa_un_borde_solo_ni_los_limites_de_una_roi(self):
        g = np.full((600, 800), 0.08, np.float32)
        g[:, :100] = 0.94
        self.assertEqual(candidatas(g, "8mm"), [])
        with self.assertRaises(ValueError):
            calibrar_referencia(g, {"id": "linea", "roi": [0, 0, 1, 1]})
        g = self.imagen()
        with self.assertRaises(ValueError):
            calibrar_referencia(g, {"id": "roi", "roi": [0, 0, 0.09, 0.15]})

    def test_dimensiones_cortadas_no_se_validan_como_completas(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            (p / "source").mkdir()
            g = self.imagen()
            cv2.imwrite(str(p / "source/ref.png"), np.uint16(g * 65535))
            anchors = [a for a, _, _ in candidatas(g, "8mm")]
            perfil = {
                "film_format": "8mm",
                "anchors": anchors,
                "physical": {"perforation_mm": [1.0, 1.0], "source": "Synthetic test"},
                "capture": {"pixels_per_mm": 200.0},
            }
            calibrar(p / "source/ref.png", perfil, p / "cal")
            cal, _, _, _ = cargar_calibracion(p / "cal")
            for a in cal["anchors"]:
                self.assertEqual(
                    a["physical_size_validation"], "both_dimensions_clipped_not_observable"
                )
                self.assertNotIn("physical_size_relative_error", a)

    def test_mascara_y_giro_usan_la_esquina_fisica_no_los_dos_bordes_del_sensor(self):
        g = self.imagen()
        a, t = calibrar_referencia(
            g, {"id": "esquina", "roi": [0, 0, 0.22, 0.4], "search_halo": True}
        )
        m = mascara_borde(g, a, [0, 0])
        self.assertFalse(m[:8].any())
        self.assertFalse(m[:, :8].any())
        self.assertTrue(m[110:140, 80:110].any())
        transform = cv2.getRotationMatrix2D((400, 300), 0.5, 1)
        actual = cv2.warpAffine(g, transform, (800, 600), borderValue=0.08)
        centro = np.r_[a["center"], 1.0]
        q = medir_orientacion(g, actual, a, transform @ centro - centro[:2])
        self.assertTrue(q["valid"], q)
        self.assertAlmostEqual(q["angle_deg"], 0.5, delta=0.06)


if __name__ == "__main__":
    unittest.main()
