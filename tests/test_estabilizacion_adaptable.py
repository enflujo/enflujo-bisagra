"""Ensayos independientes de orientación, consenso físico y conservación del trabajo base."""

import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

from bisagra_escritorio import ensayo_adaptable as ensayo
from bisagra_escritorio import estabilizacion, motor
from bisagra_escritorio import rotacion_densa as denso


class GeometriaAdaptableTests(unittest.TestCase):
    def test_giro_completo_parcial_orientaciones_polaridades_y_bajo_contraste(self):
        for parcial, oscura, giro90, contraste in [
            (False, False, 0, 0.9),
            (False, True, 1, 0.9),
            (True, False, 0, 0.9),
            (True, True, 1, 0.06),
        ]:
            with self.subTest(parcial=parcial, oscura=oscura, giro90=giro90, contraste=contraste):
                H, W = 440, 600
                imagen = np.full((H, W), 0.2, np.float32)
                x = 540 if parcial else 340
                cv2.rectangle(imagen, (x, 130), (x + 100, 310), 0.2 + contraste * 0.8, -1)
                a = {
                    "box": [x - 10, 120, min(120, W - x + 10), 200],
                    "visible_hole_box": [x, 130, min(101, W - x), 181],
                    "center": [x + min(50, (W - x) / 2), 220],
                }
                if parcial:
                    a["clipped_side"] = "right"
                if oscura:
                    imagen = 1 - imagen
                if giro90:
                    imagen = np.ascontiguousarray(np.rot90(imagen))
                    bx, by, bw, bh = a["box"]
                    vx, vy, vw, vh = a["visible_hole_box"]
                    a.update(
                        box=[by, W - bx - bw, bh, bw],
                        visible_hole_box=[vy, W - vx - vw, vh, vw],
                        center=[a["center"][1], W - a["center"][0]],
                    )
                    if parcial:
                        a["clipped_side"] = "top"
                H, W = imagen.shape
                m = cv2.getRotationMatrix2D((W / 2, H / 2), 0.6, 1)
                m[:, 2] += [2, -1]
                actual = cv2.warpAffine(imagen, m, (W, H), borderValue=float(imagen[0, 0]))
                c = np.r_[a["center"], 1.0]
                q = denso.medir_orientacion(imagen, actual, a, m @ c - c[:2])
                self.assertTrue(q["valid"], q)
                self.assertAlmostEqual(q["angle_deg"], 0.6, delta=0.06)

    def test_completa_calibrada_sin_campos_de_perforacion_parcial(self):
        a = {"kind": "perforation", "box": [100, 80, 80, 120], "center": [140, 140]}
        b = denso.trasladar_ancla(a, [5, -2])
        self.assertEqual(b["box"], [105, 78, 80, 120])
        self.assertNotIn("visible_hole_box", b)
        self.assertEqual(
            ensayo.pares_candidatos([a, {**a, "center": [140, 400]}]), [(0, 1), (1, 0)]
        )

    def test_referencias_en_desacuerdo_no_se_promedian(self):
        def q(a, k):
            return {
                "valid": True,
                "frame": 0,
                "anchor": k,
                "angle_deg": a,
                "stability_deg": 0.02,
            }

        self.assertFalse(any(m["valid"] for m in ensayo.consenso_absoluto([q(-0.4, 0), q(0.4, 1)])))
        s = ensayo.consenso_absoluto([q(0.1, 0), q(0.13, 1), q(-0.8, 2)])
        self.assertEqual([m["valid"] for m in s], [True, True, False])
        self.assertEqual(
            ensayo.pares_candidatos([{"kind": "film_edge", "box": [0, 0, 20, 400]}]), []
        )

    def test_grafo_lineal_equivale_a_minimos_cuadrados_y_preserva_saltos(self):
        rng = np.random.default_rng(12)
        n = 90
        verdad = np.zeros(n)
        verdad[30:60] = 0.6
        absolutas = [
            {
                "valid": True,
                "frame": i,
                "angle_deg": float(verdad[i] + rng.normal(0, 0.01)),
                "stability_deg": 0.02,
            }
            for i in range(n)
        ]
        relativas = [
            {
                "valid": True,
                "previous": i - 1,
                "frame": i,
                "angle_deg": float(verdad[i] - verdad[i - 1]),
                "stability_deg": 0.02,
            }
            for i in range(1, n)
        ]
        q = denso.fusionar_angulos(list(range(n)), absolutas, relativas)
        A = np.eye(n) / np.hypot(0.15, 0.02)
        b = np.array([m["angle_deg"] for m in absolutas]) / np.hypot(0.15, 0.02)
        D = np.diff(np.eye(n), axis=0) / 0.03
        db = np.diff(verdad) / 0.03
        esperado = np.linalg.lstsq(np.vstack([A, D]), np.r_[b, db], rcond=None)[0]
        np.testing.assert_allclose([q[i]["angle_deg"] for i in range(n)], esperado, atol=1e-10)
        # Long reels cannot allocate an n*n design/normal matrix.
        n = 5000
        rel = [
            {
                "valid": True,
                "previous": i - 1,
                "frame": i,
                "angle_deg": 0.5 if i == 2500 else 0.0,
                "stability_deg": 0.02,
            }
            for i in range(1, n)
        ]
        q = denso.fusionar_angulos(
            list(range(n)),
            [{"valid": True, "frame": 0, "angle_deg": 0.0, "stability_deg": 0.02}],
            rel,
        )
        self.assertAlmostEqual(q[2499]["angle_deg"], 0.0, places=6)
        self.assertAlmostEqual(q[2500]["angle_deg"], 0.5, places=6)
        self.assertTrue(q[n - 1]["valid"])

    def test_identidad_no_se_extiende_a_toda_la_bobina(self):
        pares = []
        for i in range(128):
            desde, hasta = (1, 0) if i < 64 else (0, 1)
            pares.append(
                {
                    "previous": i,
                    "frame": i + 1,
                    "hypotheses": [
                        {
                            "valid": True,
                            "from_anchor": desde,
                            "to_anchor": hasta,
                            "score": 0.99,
                            "roundtrip_px": 0.02,
                        }
                    ],
                }
            )
        enlaces, ventanas = ensayo.seleccionar_enlaces(pares, denso.Configuracion())
        self.assertEqual(len(enlaces), 128)
        self.assertEqual([v["from_anchor"] for v in ventanas], [1, 0])

    def test_grafo_sin_referencia_y_borde_recto_no_inventan_giro(self):
        q = denso.fusionar_angulos(
            [0, 1],
            [],
            [{"valid": True, "previous": 0, "frame": 1, "angle_deg": 0.4, "stability_deg": 0.02}],
        )
        self.assertFalse(q[0]["valid"])
        self.assertFalse(q[1]["valid"])
        imagen = np.zeros((300, 400), np.float32)
        imagen[:, 200:] = 1
        a = {"box": [170, 50, 60, 200], "center": [200, 150]}
        self.assertFalse(denso.medir_orientacion(imagen, imagen, a, [0, 0])["valid"])


class EnsayoAdaptableTests(unittest.TestCase):
    def baseline(self, raiz):
        fuente = raiz / "source"
        fuente.mkdir()
        imagen = np.full((400, 600), 0.04, np.float32)
        cv2.rectangle(imagen, (60, 140), (140, 260), 0.95, -1)
        for i in range(4):
            cv2.imwrite(str(fuente / f"{i:05d}.png"), np.uint16(imagen * 65535))
        p = motor.detectar(
            fuente, 0, 4, "super8", 1, lambda *a: None, threading.Event(), indice_referencia=0
        )
        return motor.ejecutar(
            p,
            [0],
            raiz / "baseline",
            1,
            18,
            {"ffmpeg": None, "encoder": "libx264"},
            lambda *a: None,
            estabilizacion.Control(),
            crear_previsualizacion=False,
        )

    def test_copia_nativa_exportable_con_una_perforacion_completa_y_fuentes_intactas(self):
        from bisagra_escritorio.exportacion import cargar_analisis

        with tempfile.TemporaryDirectory() as carpeta:
            raiz = Path(carpeta)
            base = self.baseline(raiz)
            antes = ensayo.huella_trabajo(Path(base["job"]))
            # Format labels do not choose geometry or activate the algorithm.
            r = ensayo.ejecutar(
                base["job"],
                raiz / "candidate",
                0,
                4,
                lambda *a: None,
                threading.Event(),
                video=False,
            )
            nuevo = estabilizacion.abrir_estado(r["job"])
            self.assertTrue(nuevo["complete"])
            self.assertEqual(len(nuevo["rows"]), 4)
            self.assertEqual(r["summary"]["applied"], 4)
            self.assertTrue(Path(r["project"]).exists())
            self.assertEqual(ensayo.huella_trabajo(Path(base["job"])), antes)
            self.assertNotEqual(
                base["spec"]["estimation_signature"], nuevo["spec"]["estimation_signature"]
            )
            self.assertEqual(len(cargar_analisis(r["job"])[2]), 4)
            self.assertTrue(
                all(abs(f["adaptive_estimation"]["angle_deg"]) < 0.01 for f in nuevo["rows"])
            )
            with self.assertRaises(FileExistsError):
                ensayo.ejecutar(
                    base["job"],
                    raiz / "candidate",
                    0,
                    4,
                    lambda *a: None,
                    threading.Event(),
                    video=False,
                )
            with self.assertRaisesRegex(ValueError, "encadenar"):
                ensayo.ejecutar(
                    r["job"], raiz / "chain", 0, 4, lambda *a: None, threading.Event(), video=False
                )

    def test_cancelacion_no_modifica_trabajo_original_ni_declara_copia_completa(self):
        with tempfile.TemporaryDirectory() as carpeta:
            raiz = Path(carpeta)
            base = self.baseline(raiz)
            antes = ensayo.huella_trabajo(Path(base["job"]))
            cancelacion = threading.Event()
            with self.assertRaises(InterruptedError):
                ensayo.ejecutar(
                    base["job"],
                    raiz / "cancelled",
                    0,
                    4,
                    lambda *a: cancelacion.set(),
                    cancelacion,
                    video=False,
                )
            estado = json.loads((raiz / "cancelled/estado_ensayo.json").read_text(encoding="utf8"))
            self.assertEqual(estado["state"], "cancelled")
            self.assertEqual(antes, ensayo.huella_trabajo(Path(base["job"])))
            self.assertFalse((raiz / "cancelled/analysis/progress.json").exists())

    def test_conserva_decisiones_de_revision_y_traslaciones_rechazadas(self):
        fila = {
            "ordinal": 0,
            "status": "accepted",
            "review_decision": {"action": "manual"},
            "matrix": np.eye(3).tolist(),
            "anchors": [],
        }
        medida = [{"valid": True, "frame": 0, "angle_deg": 0.5, "stability_deg": 0.02}]
        q = ensayo.resolver([fila], {}, medida, [], denso.Configuracion())[0]
        self.assertEqual(q["matrix"], fila["matrix"])
        self.assertEqual(q["adaptive_estimation"]["fallback_reason"], "preserved_review_decision")
        fila.pop("review_decision")
        fila.update(status="review", matrix=None)
        q = ensayo.resolver([fila], {}, medida, [], denso.Configuracion())[0]
        self.assertIsNone(q["matrix"])
        self.assertEqual(
            q["adaptive_estimation"]["fallback_reason"], "baseline_translation_not_valid"
        )

    def test_interfaz_ofrece_prueba_en_estabilizacion_y_configura_intervalo(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication

        from bisagra_escritorio.aplicacion import Ventana
        from bisagra_escritorio.dialogo_adaptable import DialogoAdaptable

        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as carpeta:
            raiz = Path(carpeta)
            base = self.baseline(raiz)
            with patch.object(Ventana, "iniciar_tarea"):
                ventana = Ventana()
                self.assertIn("adaptable", ventana.boton_adaptable.text())
                self.assertFalse(ventana.boton_adaptable.isEnabled())
                ventana.close()
            d = DialogoAdaptable(base["job"], 2)
            self.assertEqual(d.cantidad.maximum(), 4)
            self.assertTrue(d.video.isChecked())
            d.inicio.setValue(2)
            self.assertEqual(d.cantidad.maximum(), 2)
            d.todo.setChecked(True)
            self.assertFalse(d.inicio.isEnabled())
            d.close()
            app.processEvents()


if __name__ == "__main__":
    unittest.main()
