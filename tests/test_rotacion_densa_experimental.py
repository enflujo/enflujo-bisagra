"""Medición de orientación y ensayos de giro con sus límites de evidencia física."""

import json
import unittest

import cv2
import numpy as np

from experimentos.rotacion_densa import (
    Configuracion,
    fusionar_angulos,
    informacion_angular,
    mascara_borde,
    medir_orientacion,
    pose_con_giro,
    seleccionar_direccion,
    ventana_con_mascara,
)


class RotacionDensaExperimentalTests(unittest.TestCase):
    def imagen(self, oscura=False, giros=0):
        ref = np.full((500, 700), 0.06, np.float32)
        cv2.rectangle(ref, (620, 140), (740, 340), 0.95, -1)
        # Camera texture away from the physical perimeter must not be used.
        ref = np.ascontiguousarray(np.rot90(1 - ref if oscura else ref, giros))
        if giros == 0:
            a = {
                "box": [608, 128, 62, 224],
                "visible_hole_box": [620, 140, 80, 201],
                "center": [639, 240],
                "clipped_side": "right",
            }
        elif giros == 1:
            a = {
                "box": [128, 30, 224, 62],
                "visible_hole_box": [140, 0, 201, 80],
                "center": [240, 61],
                "clipped_side": "top",
            }
        return ref, a

    def test_giros_conocidos_en_perforaciones_parciales_y_ambas_polaridades(self):
        for oscura in [False, True]:
            for giros in [0, 1]:
                ref, a = self.imagen(oscura, giros)
                H, W = ref.shape
                for angulo in [-0.5, 0, 0.5]:
                    with self.subTest(oscura=oscura, giros=giros, angulo=angulo):
                        m = cv2.getRotationMatrix2D((W / 2, H / 2), angulo, 1)
                        m[:, 2] += [3, -2]
                        actual = cv2.warpAffine(
                            ref, m, (W, H), borderValue=0.94 if oscura else 0.06
                        )
                        centro = np.r_[a["center"], 1.0]
                        delta = m @ centro - centro[:2]
                        medida = medir_orientacion(ref, actual, a, delta)
                        self.assertTrue(medida["valid"], medida)
                        self.assertAlmostEqual(medida["angle_deg"], angulo, delta=0.04)
                        self.assertLess(medida["roundtrip_px"], 0.2)
                        json.dumps(medida, allow_nan=False)

    def test_borde_recto_y_circulo_simetrico_no_justifican_pose_completa(self):
        ys, xs = np.indices((400, 500))
        radio = np.sqrt((xs - 250) ** 2 + (ys - 200) ** 2)
        circulo = (0.05 + 0.9 / (1 + np.exp(np.clip((radio - 60) / 1.5, -50, 50)))).astype(
            np.float32
        )
        a = {"box": [180, 110, 140, 180], "visible_hole_box": [190, 120, 121, 161]}
        mascara = mascara_borde(circulo, a, [0, 0])
        self.assertLess(informacion_angular(circulo, mascara), Configuracion().informacion_minima)
        self.assertFalse(medir_orientacion(circulo, circulo, a, [0, 0])["valid"])
        linea = np.full_like(circulo, 0.05)
        linea[:, 250:] = 0.95
        self.assertEqual(informacion_angular(linea, mascara_borde(linea, a, [0, 0])), 0)
        self.assertFalse(medir_orientacion(linea, linea, a, [0, 0])["valid"])

    def test_imagen_plana_y_cambio_de_geometria_se_rechazan(self):
        ref, a = self.imagen()
        self.assertFalse(medir_orientacion(ref, np.full_like(ref, 0.5), a, [0, 0])["valid"])
        self.assertFalse(medir_orientacion(ref, ref[:-1], a, [0, 0])["valid"])

    def test_mascara_excluye_sensor_e_interior_sin_contorno_fisico(self):
        ref = np.full((500, 700), 0.05, np.float32)
        cv2.rectangle(ref, (400, 100), (699, 400), 0.95, -1)
        cv2.rectangle(ref, (510, 220), (560, 270), 0.2, -1)
        a = {
            "box": [388, 88, 260, 324],
            "visible_hole_box": [400, 100, 300, 301],
            "clipped_side": "right",
        }
        m = mascara_borde(ref, a, [0, 0])
        self.assertFalse(m[:8].any())
        self.assertFalse(m[-8:].any())
        self.assertFalse(m[:, :8].any())
        self.assertFalse(m[:, -8:].any())
        self.assertFalse(m[210:280, 500:570].any())
        self.assertTrue(m[150:350, 395:405].any())

    def test_direccion_exige_identidad_persistente_y_no_ambigua(self):
        pares = []
        for i in range(5):
            pares.append(
                {
                    "hypotheses": [
                        {
                            "valid": True,
                            "from_anchor": 1,
                            "to_anchor": 0,
                            "score": 0.99,
                            "roundtrip_px": 0.03,
                        },
                        {
                            "valid": True,
                            "from_anchor": 0,
                            "to_anchor": 1,
                            "score": 0.965,
                            "roundtrip_px": 0.04,
                        },
                    ]
                }
            )
        d = seleccionar_direccion(pares)
        self.assertTrue(d["valid"])
        self.assertEqual((d["from_anchor"], d["to_anchor"]), (1, 0))
        for p in pares:
            p["hypotheses"][1]["score"] = 0.99
        self.assertFalse(seleccionar_direccion(pares)["valid"])
        self.assertFalse(seleccionar_direccion(pares[:2])["valid"])

    def test_incremento_medido_conserva_un_salto_real_sin_suavizarlo(self):
        indices = list(range(9))
        verdad = np.array([0, 0, 0, 0.5, 0.5, 0.5, 0, 0, 0.0])
        absolutas = [
            {"valid": True, "frame": i, "angle_deg": float(verdad[i]), "stability_deg": 0.02}
            for i in indices
        ]
        relativas = [
            {
                "valid": True,
                "previous": i - 1,
                "frame": i,
                "angle_deg": float(verdad[i] - verdad[i - 1]),
                "stability_deg": 0.02,
            }
            for i in indices[1:]
        ]
        q = fusionar_angulos(indices, absolutas, relativas)
        np.testing.assert_allclose([q[i]["angle_deg"] for i in indices], verdad, atol=1e-10)

    def test_variacion_de_huecos_no_fuerza_giros_periodicos(self):
        indices = list(range(21))
        relativas = [
            {"valid": True, "previous": i - 1, "frame": i, "angle_deg": 0.0, "stability_deg": 0.02}
            for i in indices[1:]
        ]
        absolutas = []
        for i in indices:
            for sesgo in [-0.12, 0.12]:
                absolutas.append(
                    {
                        "valid": True,
                        "frame": i,
                        "angle_deg": sesgo + (0.3 if i == 9 else 0),
                        "stability_deg": 0.02,
                    }
                )
        q = fusionar_angulos(indices, absolutas, relativas)
        self.assertLess(abs(q[9]["angle_deg"] - q[8]["angle_deg"]), 0.02)
        self.assertLess(abs(q[9]["angle_deg"]), 0.06)

    def test_componente_sin_anclaje_no_inventa_angulo_cero(self):
        relativas = [
            {"valid": True, "previous": 1, "frame": 2, "angle_deg": 0.1, "stability_deg": 0.02}
        ]
        r = fusionar_angulos([1, 2, 3], [], relativas)
        self.assertTrue(all(not x["valid"] for x in r.values()))
        r = fusionar_angulos(
            [1, 2, 3],
            [{"valid": True, "frame": 1, "angle_deg": 0.2, "stability_deg": 0.02}],
            relativas,
        )
        self.assertTrue(r[1]["valid"])
        self.assertTrue(r[2]["valid"])
        self.assertFalse(r[3]["valid"])

    def test_pose_rigida_en_originales_y_traslacion_equilibrada(self):
        S = np.array([[3.38, 0, 1.19], [0, 3040 / 899, (3040 / 899 - 1) / 2], [0, 0, 1.0]])
        fila = {"metadata": {"analysis_to_original": S.tolist()}, "anchors": []}
        for p, desplazamiento in [([950, 120], [8, 4]), ([950, 750], [12, 4])]:
            fila["anchors"].append(
                {
                    "valid": True,
                    "reference_center": p,
                    "current_center": (np.array(p) + desplazamiento).tolist(),
                }
            )
        copia = json.loads(json.dumps(fila))
        pose = pose_con_giro(fila, 0.2, {"analysis_to_original": S.tolist()})
        m = np.array(pose["matrix_source_to_reference_original"])
        a = np.array(pose["matrix"])
        np.testing.assert_allclose(m[:2, :2].T @ m[:2, :2], np.eye(2), atol=1e-12)
        np.testing.assert_allclose(S @ a @ np.linalg.inv(S), m, atol=1e-12)
        self.assertEqual(fila, copia)
        plano = pose_con_giro(fila, 0, {"analysis_to_original": S.tolist()})
        np.testing.assert_allclose(
            np.array(plano["matrix_source_to_reference_original"])[:2, 2],
            [-33.8, -4 * S[1, 1]],
            atol=1e-10,
        )

    def test_misma_perforacion_trasladada_entre_extremos_con_giro(self):
        ref = np.full((900, 1200), 0.06, np.float32)
        cv2.rectangle(ref, (1080, 650), (1230, 850), 0.95, -1)
        a = {
            "box": [1068, 638, 100, 224],
            "visible_hole_box": [1080, 650, 120, 201],
            "center": [1118, 750],
            "clipped_side": "right",
        }
        for angulo in [-0.4, 0.4]:
            with self.subTest(angulo=angulo):
                m = cv2.getRotationMatrix2D((600, 450), angulo, 1)
                m[:, 2] += [8, -570]
                actual = cv2.warpAffine(ref, m, (1200, 900), borderValue=0.06)
                centro = np.r_[a["center"], 1.0]
                delta = m @ centro - centro[:2]
                q = medir_orientacion(ref, actual, a, delta)
                self.assertTrue(q["valid"], q)
                self.assertAlmostEqual(q["angle_deg"], angulo, delta=0.04)
                self.assertGreater(q["score"], 0.98)

    def test_ventana_local_conserva_centros_de_pixel_y_mascara_de_disponibilidad(self):
        imagen = np.arange(20, dtype=np.float32).reshape(4, 5)
        mascara = np.full((4, 5), 255, np.uint8)
        recorte, valida = ventana_con_mascara(imagen, mascara, -2, -1, 8, 7)
        np.testing.assert_array_equal(recorte[1:5, 2:7], imagen)
        self.assertFalse(valida[:1].any())
        self.assertFalse(valida[:, :2].any())
        self.assertEqual(np.count_nonzero(valida), 20)

    def test_ensayo_respeta_limites_de_movimiento_y_conserva_respaldo(self):
        from experimentos.comparar_rotacion import resolver

        fila = {
            "ordinal": 0,
            "status": "review",
            "reason": "displacement_outside_capture_limits",
            "matrix": None,
            "metadata": {"analysis_shape": [900, 1200], "analysis_to_original": np.eye(3).tolist()},
            "anchors": [
                {
                    "valid": True,
                    "current_center": [1500.0, 200.0],
                    "reference_center": [900.0, 200.0],
                }
            ],
        }
        cal = {
            "reference_meta": {"analysis_to_original": np.eye(3).tolist()},
            "profile": {"settings": {"max_translation_fraction": 0.2}},
        }
        medidas = {
            "absolute": [{"valid": True, "frame": 0, "angle_deg": 0.0, "stability_deg": 0.02}],
            "pairs": [],
        }
        filas, _, _ = resolver([0], medidas, {0: fila}, cal, Configuracion())
        self.assertEqual(filas[0]["status"], "review")
        self.assertIsNone(filas[0]["matrix"])
        self.assertTrue(filas[0]["experimental_pose"]["baseline_fallback"])
        self.assertEqual(filas[0]["experimental_pose"]["fallback_reason"], "capture_motion_limits")


if __name__ == "__main__":
    unittest.main()
