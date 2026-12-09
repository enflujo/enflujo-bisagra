"""Observabilidad, consenso y conversión de partes físicas a coordenadas originales."""

import copy
import json
import unittest
from concurrent.futures import ThreadPoolExecutor

import cv2
import numpy as np

from bisagra.detectores import (
    calibrar_referencia,
    localizar,
    localizar_completa,
    localizar_parte_fisica,
    preparar_referencia,
)
from bisagra.geometria import ajustar_geometria, convertir_resultado
from bisagra.perfiles import PREDETERMINADOS, validar_perfil

AJUSTES = {**PREDETERMINADOS, "model": "physical-auto"}


class GeometriaLocalTests(unittest.TestCase):
    def observaciones(self, angulo=0.35, desplazamiento=(7, -4), recortada=True):
        puntos = np.array([[900.0, 120.0], [900.0, 260.0], [890.0, 700.0], [890.0, 840.0]])
        matriz = np.eye(3)
        matriz[:2] = cv2.getRotationMatrix2D((600, 450), angulo, 1)
        matriz[:2, 2] += desplazamiento
        actuales = puntos @ matriz[:2, :2].T + matriz[:2, 2]
        observaciones = []
        for j in range(2):
            partes = [
                {
                    "corner": nombre,
                    "valid": True,
                    "quality": 0.96,
                    "reference_center": puntos[i].tolist(),
                    "current_center": actuales[i].tolist(),
                }
                for i, nombre in [(j * 2, "tl"), (j * 2 + 1, "bl")]
            ]
            referencia = puntos[j * 2 : j * 2 + 2].mean(0)
            actual = actuales[j * 2 : j * 2 + 2].mean(0)
            observaciones.append(
                {
                    "valid": True,
                    "quality": 0.96,
                    "reference_center": referencia.tolist(),
                    "current_center": actual.tolist(),
                    "displacement": (actual - referencia).tolist(),
                    "rotation_eligible": not recortada,
                    "landmarks": partes,
                }
            )
        return observaciones, matriz

    def test_dos_perforaciones_parciales_observan_giro_con_esquinas_medidas(self):
        obs, movimiento = self.observaciones()
        viejo = ajustar_geometria(obs, (900, 1200), PREDETERMINADOS)
        self.assertEqual(viejo["status"], "review")
        resultado = ajustar_geometria(obs, (900, 1200), AJUSTES)
        self.assertEqual(resultado["status"], "accepted")
        self.assertEqual(resultado["reason"], "physical_landmark_consensus")
        self.assertEqual(resultado["rotation_evidence"]["landmarks"], 4)
        np.testing.assert_allclose(np.array(resultado["matrix"]) @ movimiento, np.eye(3), atol=1e-9)

    def test_recupera_geometria_aunque_las_plantillas_enteras_fallen(self):
        obs, movimiento = self.observaciones()
        for o in obs:
            o["valid"] = False
            o["reason"] = "search_boundary"
        # One corner exits the sensor; the three others still measure this pose.
        obs[1]["landmarks"][1]["valid"] = False
        resultado = ajustar_geometria(obs, (900, 1200), AJUSTES)
        self.assertEqual(resultado["status"], "accepted")
        self.assertEqual(resultado["rotation_evidence"]["landmarks"], 3)
        np.testing.assert_allclose(np.array(resultado["matrix"]) @ movimiento, np.eye(3), atol=1e-9)

    def test_deformacion_local_y_una_esquina_danada(self):
        obs, movimiento = self.observaciones()
        obs[1]["landmarks"][0]["current_center"][1] += 0.7
        obs[1]["landmarks"][1]["current_center"][0] += 30
        resultado = ajustar_geometria(obs, (900, 1200), AJUSTES)
        self.assertEqual(resultado["status"], "accepted")
        self.assertEqual(resultado["rotation_evidence"]["landmarks"], 3)
        prueba = np.array([[300.0, 300.0, 1.0], [600, 450, 1.0], [850, 700, 1.0]])
        error = prueba @ (np.array(resultado["matrix"]) @ movimiento).T - prueba
        self.assertLess(np.max(np.linalg.norm(error[:, :2], axis=1)), 1)

    def test_dos_centros_sin_esquinas_no_justifican_automaticamente_un_giro(self):
        obs, _ = self.observaciones()
        for o in obs:
            o.pop("landmarks")
        resultado = ajustar_geometria(obs, (900, 1200), AJUSTES)
        self.assertEqual(resultado["status"], "accepted")
        self.assertEqual(resultado["model"], "translation")
        self.assertLess(
            resultado["physical_geometry"]["max_residual_px"], AJUSTES["anchor_residual_max_px"]
        )

    def test_geometria_insuficiente_ambigua_o_incompatible_se_rechaza(self):
        casos = []
        obs, _ = self.observaciones(angulo=1)
        obs[0]["landmarks"] = []
        obs[1]["landmarks"] = []
        casos.append(obs)
        obs, _ = self.observaciones(angulo=1)
        obs[1]["landmarks"] = copy.deepcopy(obs[0]["landmarks"])
        casos.append(obs)
        obs, _ = self.observaciones(angulo=4)
        casos.append(obs)
        obs, _ = self.observaciones(angulo=1)
        for p in obs[1]["landmarks"]:
            p["current_center"][1] += 35
        casos.append(obs)
        obs, _ = self.observaciones(angulo=1)
        for o in obs:
            for p in o["landmarks"]:
                p["current_center"] = (np.array(p["reference_center"]) * 1.04 + [7, -4]).tolist()
        casos.append(obs)
        obs, _ = self.observaciones(desplazamiento=(600, -4))
        casos.append(obs)
        for caso in casos:
            with self.subTest(caso=casos.index(caso)):
                self.assertEqual(ajustar_geometria(caso, (900, 1200), AJUSTES)["status"], "review")

    def test_no_confunde_una_sola_esquina_con_una_referencia_completa(self):
        obs, _ = self.observaciones()
        for o in obs:
            o["valid"] = False
            o["landmarks"] = o["landmarks"][:1]
        self.assertEqual(ajustar_geometria(obs, (900, 1200), AJUSTES)["status"], "review")

    def test_traslacion_con_una_referencia_conserva_su_comportamiento(self):
        obs, _ = self.observaciones(angulo=0)
        resultado = ajustar_geometria(obs[:1], (900, 1200), AJUSTES)
        self.assertEqual(resultado["model"], "translation")
        np.testing.assert_allclose(np.array(resultado["matrix"])[:2, 2], [-7, 4], atol=1e-9)

    def test_imagenes_giro_recorte_y_movimiento_independiente_de_escena(self):
        g = np.full((900, 1200), 0.06, np.float32)
        cv2.rectangle(g, (1070, 80), (1230, 260), 0.94, -1)
        cv2.rectangle(g, (1060, 660), (1230, 840), 0.94, -1)
        rng = np.random.default_rng(5)
        g[300:600, 300:850] = rng.uniform(0.1, 0.8, (300, 550))
        referencias = []
        for i, zona in enumerate([[0.78, 0, 1, 0.4], [0.77, 0.6, 1, 1]]):
            a, t = calibrar_referencia(g, {"id": str(i), "roi": zona, "search_halo": True})
            referencias.append((preparar_referencia(t, a), t))
        for angulo in [-0.65, 0, 0.65]:
            with self.subTest(angulo=angulo):
                movimiento = np.eye(3)
                movimiento[:2] = cv2.getRotationMatrix2D((600, 450), angulo, 1)
                movimiento[:2, 2] += [6, -3]
                actual = cv2.warpAffine(g, movimiento[:2], (1200, 900), borderValue=0.06)
                actual[300:600, 300:850] = rng.uniform(0.1, 0.8, (300, 550))
                obs = [localizar(actual, t, a, AJUSTES) for a, t in referencias]
                resultado = ajustar_geometria(obs, g.shape, AJUSTES)
                self.assertEqual(resultado["status"], "accepted", resultado)
                self.assertEqual(resultado["model"], "rigid" if angulo else "translation")
                prueba = np.array([[100.0, 100.0, 1.0], [600, 450, 1.0], [1000, 800, 1.0]])
                error = prueba @ (np.array(resultado["matrix"]) @ movimiento).T - prueba
                self.assertLess(np.max(np.linalg.norm(error[:, :2], axis=1)), 0.5)
                blank = [
                    localizar(np.full_like(actual, 0.94), t, a, AJUSTES) for a, t in referencias
                ]
                self.assertEqual(ajustar_geometria(blank, g.shape, AJUSTES)["status"], "review")

    def test_perfil_admite_el_modelo_fisico_automatico(self):
        p = validar_perfil(
            {
                "film_format": "super8",
                "anchors": [{"id": "p", "roi": [0, 0, 0.3, 1]}],
                "settings": {"model": "physical-auto"},
            }
        )
        self.assertEqual(p["settings"]["model"], "physical-auto")

    def test_entrega_rigida_y_mapa_exacto_con_reduccion_anisotropa(self):
        from bisagra_escritorio.puente_resolve import parametros_fusion

        obs, movimiento = self.observaciones()
        S = np.array([[3.38, 0, 1.19], [0, 3040 / 899, (3040 / 899 - 1) / 2], [0, 0, 1.0]])
        resultado = ajustar_geometria(obs, (900, 1200), AJUSTES)
        meta = {"analysis_to_original": S.tolist()}
        convertido = convertir_resultado(resultado, obs, meta, meta)
        original = np.array(convertido["matrix_source_to_reference_original"])
        analisis = np.array(convertido["matrix"])
        np.testing.assert_allclose(original[:2, :2].T @ original[:2, :2], np.eye(2), atol=1e-12)
        np.testing.assert_allclose(S @ analisis @ np.linalg.inv(S), original, atol=1e-12)
        parametros_fusion(original, (3040, 4056))

    def test_partes_repetidas_o_inconsistentes_no_invalidan_otra_referencia_fiable(self):
        obs, _ = self.observaciones(angulo=0)
        obs[0]["valid"] = False
        obs[0]["landmarks"] = obs[0]["landmarks"][:1]
        obs[0]["landmarks"][0]["current_center"][1] += 15
        resultado = ajustar_geometria(obs, (900, 1200), AJUSTES)
        self.assertEqual(resultado["status"], "accepted")
        self.assertEqual(resultado["model"], "translation")
        self.assertIn("local_geometry_failure", resultado)

    def test_residuo_de_cada_region_admite_particularidades_del_soporte(self):
        obs, _ = self.observaciones(angulo=0)
        for signo, o in zip([-1, 1], obs):
            o["current_center"][1] += signo * 1.9
            for j, p in enumerate(o["landmarks"]):
                p["current_center"][1] += signo * 1.9 + (-1 if j == 0 else 1) * 2
        self.assertEqual(ajustar_geometria(obs, (900, 1200), PREDETERMINADOS)["status"], "review")
        resultado = ajustar_geometria(obs, (900, 1200), AJUSTES)
        self.assertEqual(resultado["status"], "accepted")
        self.assertEqual(resultado["reason"], "physical_region_consensus")
        self.assertLessEqual(resultado["physical_geometry"]["max_residual_px"], 2)
        np.testing.assert_allclose(np.array(resultado["matrix"])[:2, 2], [-7, 4], atol=1e-9)

    def test_variacion_de_punzonado_no_introduce_un_giro_en_la_imagen(self):
        obs, movimiento = self.observaciones(angulo=0)
        for variacion, o in zip([1.5, -1.5], obs):
            o["current_center"][0] += variacion
            for p in o["landmarks"]:
                p["current_center"][0] += variacion
        resultado = ajustar_geometria(obs, (900, 1200), AJUSTES)
        self.assertEqual(resultado["status"], "accepted")
        self.assertEqual(resultado["model"], "translation")
        self.assertFalse(resultado["physical_geometry"]["rotation_test"]["confirmed"])
        np.testing.assert_allclose(np.array(resultado["matrix"]) @ movimiento, np.eye(3), atol=1e-9)

    def test_consenso_considera_incertidumbre_medida_sin_admitir_grandes_errores(self):
        obs, _ = self.observaciones(angulo=0)
        for variacion, ida_vuelta, o in zip([2.1, -2.1], [0.28, 0.18], obs):
            o["current_center"][0] += variacion
            o["roundtrip_px"] = ida_vuelta
            o["landmarks"] = []
        resultado = ajustar_geometria(obs, (900, 1200), AJUSTES)
        self.assertEqual(resultado["status"], "accepted")
        for region in resultado["physical_geometry"]["regions"]:
            self.assertLess(region["residual_px"], region["residual_limit_px"])
            self.assertLessEqual(region["measurement_uncertainty_px"], 0.5)
        obs[0]["current_center"][0] += 3
        self.assertEqual(ajustar_geometria(obs, (900, 1200), AJUSTES)["status"], "review")

    def test_recupera_salto_de_arrastre_sin_salir_de_limites_o_zona_explicita(self):
        ref = np.full((600, 800), 0.05, np.float32)
        cv2.rectangle(ref, (60, 100), (140, 240), 0.95, -1)
        for oscura in [False, True]:
            with self.subTest(oscura=oscura):
                imagen = 1 - ref if oscura else ref
                a, t = calibrar_referencia(
                    imagen,
                    {
                        "id": "p",
                        "roi": [0, 0.08, 0.25, 0.45],
                        "search_halo": True,
                        "polarity": "dark" if oscura else "bright",
                    },
                )
                actual = cv2.warpAffine(
                    imagen,
                    np.float32([[1, 0, 5], [0, 1, 180]]),
                    (800, 600),
                    borderValue=0.95 if oscura else 0.05,
                )
                self.assertFalse(localizar(actual, t, a, PREDETERMINADOS)["valid"])
                medida = localizar(actual, t, a, AJUSTES)
                self.assertTrue(medida["valid"], medida)
                self.assertEqual(medida["search_recovery"], "capture_motion_limits")
                np.testing.assert_allclose(medida["displacement"], [5, 180], atol=0.2)
                self.assertFalse(
                    localizar(actual, t, {**a, "search_roi": a["roi"]}, AJUSTES)["valid"]
                )
                demasiado = cv2.warpAffine(
                    imagen,
                    np.float32([[1, 0, 5], [0, 1, 220]]),
                    (800, 600),
                    borderValue=0.95 if oscura else 0.05,
                )
                self.assertFalse(localizar(demasiado, t, a, AJUSTES)["valid"])

    def test_region_entera_no_duplica_votos_de_sus_esquinas(self):
        obs, movimiento = self.observaciones()
        referencia = obs[0]["reference_center"]
        actual = obs[0]["current_center"]
        obs[0]["landmarks"] = [
            {
                "corner": "whole",
                "valid": True,
                "quality": 0.95,
                "reference_center": referencia,
                "current_center": actual,
            }
        ]
        resultado = ajustar_geometria(obs, (900, 1200), AJUSTES)
        self.assertEqual(resultado["rotation_evidence"]["landmarks"], 3)
        np.testing.assert_allclose(np.array(resultado["matrix"]) @ movimiento, np.eye(3), atol=1e-9)

    def test_bordes_recuperan_huecos_con_luminosidad_o_marcas_variables(self):
        ref = np.full((600, 800), 0.05, np.float32)
        cv2.rectangle(ref, (60, 200), (150, 350), 0.95, -1)
        a, t = calibrar_referencia(ref, {"id": "p", "roi": [0, 0.1, 0.3, 0.9], "search_halo": True})
        for cambio in ["gradiente", "mancha", "raya"]:
            with self.subTest(cambio=cambio):
                actual = np.full_like(ref, 0.05)
                cv2.rectangle(actual, (67, 196), (157, 346), 0.95, -1)
                if cambio == "gradiente":
                    actual[196:347, 67:158] = np.linspace(0.2, 0.95, 151)[:, None]
                elif cambio == "mancha":
                    cv2.circle(actual, (112, 265), 35, 0.2, -1)
                else:
                    actual[245:280, 67:158] = 0.2
                self.assertFalse(localizar_completa(actual, t, a, PREDETERMINADOS)["valid"])
                medida = localizar_parte_fisica(actual, t, a, AJUSTES)
                self.assertTrue(medida["valid"], medida)
                self.assertEqual(medida["refinement_source"], "physical_edges")
                np.testing.assert_allclose(medida["displacement"], [7, -4], atol=0.2)

    def test_geometrias_redondeadas_orientaciones_polaridades_y_giros(self):
        def dibujar(imagen, x, y, w, h, radio):
            cv2.rectangle(imagen, (x + radio, y), (x + w - radio, y + h), 0.95, -1)
            cv2.rectangle(imagen, (x, y + radio), (x + w, y + h - radio), 0.95, -1)
            for cx in [x + radio, x + w - radio]:
                for cy in [y + radio, y + h - radio]:
                    cv2.circle(imagen, (cx, cy), radio, 0.95, -1)

        for ancho, alto, radio in [(100, 120, 12), (140, 100, 18), (90, 180, 16)]:
            for oscura in [False, True]:
                for giros in [0, 1]:
                    g = np.full((800, 1000), 0.06, np.float32)
                    dibujar(g, 940, 60, ancho, alto, radio)
                    dibujar(g, 930, 580, ancho, alto, radio)
                    g = np.ascontiguousarray(np.rot90(1 - g if oscura else g, giros))
                    H, W = g.shape
                    zonas = (
                        [[0.72, 0, 1, 0.4], [0.72, 0.58, 1, 1]]
                        if not giros
                        else [[0, 0, 0.4, 0.28], [0.58, 0, 1, 0.28]]
                    )
                    referencias = []
                    for i, zona in enumerate(zonas):
                        a, t = calibrar_referencia(
                            g,
                            {
                                "id": str(i),
                                "roi": zona,
                                "polarity": "dark" if oscura else "bright",
                                "search_halo": True,
                            },
                        )
                        referencias.append((preparar_referencia(t, a), t))
                    for angulo in [-0.4, 0, 0.4]:
                        with self.subTest(
                            ancho=ancho, alto=alto, oscura=oscura, giros=giros, angulo=angulo
                        ):
                            movimiento = np.eye(3)
                            movimiento[:2] = cv2.getRotationMatrix2D((W / 2, H / 2), angulo, 1)
                            movimiento[:2, 2] += [3, -2]
                            actual = cv2.warpAffine(
                                g, movimiento[:2], (W, H), borderValue=0.94 if oscura else 0.06
                            )
                            observaciones = [
                                localizar(actual, t, a, AJUSTES) for a, t in referencias
                            ]
                            resultado = ajustar_geometria(observaciones, g.shape, AJUSTES)
                            self.assertEqual(resultado["status"], "accepted", resultado)
                            puntos = np.array(
                                [
                                    [W * 0.2, H * 0.2, 1.0],
                                    [W * 0.5, H * 0.5, 1.0],
                                    [W * 0.8, H * 0.8, 1.0],
                                ]
                            )
                            error = puntos @ (np.array(resultado["matrix"]) @ movimiento).T - puntos
                            self.assertLess(np.max(np.linalg.norm(error[:, :2], axis=1)), 0.8)

    def test_paralelismo_y_serializacion_conservan_medidas_y_plantillas(self):
        ref = np.full((900, 1200), 0.06, np.float32)
        cv2.rectangle(ref, (1070, 80), (1230, 260), 0.94, -1)
        cv2.rectangle(ref, (1060, 660), (1230, 840), 0.94, -1)
        referencias = []
        for i, zona in enumerate([[0.78, 0, 1, 0.4], [0.77, 0.6, 1, 1]]):
            a, t = calibrar_referencia(ref, {"id": str(i), "roi": zona, "search_halo": True})
            referencias.append((preparar_referencia(t, a), t))
        copias = copy.deepcopy(referencias)
        imagenes = []
        for i in range(8):
            m = cv2.getRotationMatrix2D((600, 450), i * 0.06, 1)
            m[:, 2] += [i / 2, -i / 3]
            imagenes.append(cv2.warpAffine(ref, m, (1200, 900), borderValue=0.06))

        def medir(g):
            obs = [localizar(g, t, a, AJUSTES) for a, t in referencias]
            copia = json.loads(json.dumps(obs, allow_nan=False))
            r = ajustar_geometria(obs, g.shape, AJUSTES)
            q = ajustar_geometria(copia, g.shape, AJUSTES)
            self.assertEqual(r["status"], "accepted")
            self.assertEqual(r["matrix"], q["matrix"])
            return r["matrix"]

        serial = [medir(g) for g in imagenes]
        with ThreadPoolExecutor(max_workers=4) as pool:
            paralelo = list(pool.map(medir, imagenes))
        np.testing.assert_allclose(serial, paralelo, atol=1e-7, rtol=0)
        for (a, t), (b, u) in zip(referencias, copias):
            np.testing.assert_array_equal(t, u)
            np.testing.assert_array_equal(a["_template_edges"], b["_template_edges"])
            for (_, parte, orden), (_, copia, otra) in zip(
                a["_prepared_parts"], b["_prepared_parts"]
            ):
                np.testing.assert_array_equal(parte, copia)
                np.testing.assert_array_equal(orden["_template_edges"], otra["_template_edges"])


if __name__ == "__main__":
    unittest.main()
