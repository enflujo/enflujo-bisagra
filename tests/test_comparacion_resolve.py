"""Comprobaciones de orientación y registro usadas en la comparación con Resolve."""

import unittest

import cv2
import numpy as np

from herramientas.investigacion.comparar_resolve import match
from herramientas.investigacion.verificar_rotacion_fisica import side_angle


class RotationChecks(unittest.TestCase):
    def test_physical_side_angle(self):
        g = np.full((760, 1014), 10, np.uint8)
        cv2.rectangle(g, (65, 290), (184, 449), 255, -1)
        for angulo in [-0.6, 0, 0.6]:
            imagen = cv2.warpAffine(g, cv2.getRotationMatrix2D((125, 370), angulo, 1), (1014, 760))
            resultado = side_angle(imagen)
            self.assertTrue(resultado["valid"])
            self.assertLess(abs(resultado["angle"] - angulo), 0.03)
        self.assertFalse(side_angle(np.zeros_like(g))["valid"])

    def test_same_frame_rotation_registration(self):
        rng = np.random.default_rng(438)
        g = cv2.GaussianBlur(rng.integers(0, 256, (760, 1014), dtype=np.uint8), (5, 5), 1)
        rotated = cv2.warpAffine(g, cv2.getRotationMatrix2D((507, 380), 2, 1), (1014, 760))
        resultado = match(g, rotated)
        self.assertTrue(resultado["valid"])
        self.assertLess(abs(resultado["angle_source_to_mov_deg"] + 2), 0.03)


if __name__ == "__main__":
    unittest.main()
