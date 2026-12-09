"""Detección de propuestas, análisis paralelo y protección de las fuentes del escritorio."""

import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np

from bisagra.entrada_salida import inventario
from bisagra.proceso import calibrar, cargar_calibracion
from bisagra_escritorio.motor import analizar_fotograma, candidatas, detectar, leer_verificado


class DesktopTests(unittest.TestCase):
    def secuencia(self, raiz):
        raiz.mkdir()
        g = np.full((600, 800), 2000, np.uint16)
        cv2.rectangle(g, (50, 200), (130, 320), 60000, -1)
        for i in range(8):
            imagen = cv2.warpAffine(g, np.float32([[1, 0, i], [0, 1, i * 2]]), (800, 600))
            cv2.imwrite(str(raiz / f"{i:05d}.png"), imagen)

    def test_discovery_and_parallel_numerical_parity(self):
        with tempfile.TemporaryDirectory() as d:
            raiz = Path(d) / "source"
            self.secuencia(raiz)
            p = detectar(raiz, 0, 8, "super8", 4, lambda *args: None, threading.Event())
            self.assertTrue(p["proposals"])
            self.assertEqual(p["proposals"][0]["coverage"], 1)
            perfil = {"film_format": "super8", "anchors": [p["proposals"][0]["anchor"]]}
            calibrar(raiz / p["files"][p["reference_index"]]["name"], perfil, Path(d) / "cal")
            cal, perfil, referencia, plantillas = cargar_calibracion(Path(d) / "cal")
            trabajos = [
                (raiz, e, i, cal, perfil, referencia, plantillas, threading.Event())
                for i, e in enumerate(p["files"])
            ]
            serial = [analizar_fotograma(j) for j in trabajos]
            with ThreadPoolExecutor(max_workers=4) as grupo_tareas:
                parallel = list(grupo_tareas.map(analizar_fotograma, trabajos))
            for (a, im), (b, otra) in zip(serial, parallel):
                self.assertEqual(a["matrix"], b["matrix"])
                self.assertEqual(a["status"], "accepted")
                np.testing.assert_array_equal(im, otra)

    def test_no_physical_proposals_for_blank_image(self):
        self.assertEqual(candidatas(np.ones((600, 800), np.float32) * 0.5, "super8"), [])

    def test_center_scene_not_used_for_lateral_format(self):
        g = np.full((600, 800), 0.05, np.float32)
        g[240:320, 360:440] = 0.95
        self.assertEqual(candidatas(g, "super8"), [])

    def test_cancel_and_changed_source(self):
        with tempfile.TemporaryDirectory() as d:
            raiz = Path(d) / "source"
            self.secuencia(raiz)
            cancelacion = threading.Event()
            cancelacion.set()
            with self.assertRaises(InterruptedError):
                detectar(raiz, 0, 8, "super8", 2, lambda *a: None, cancelacion)
            entrada = inventario(raiz)[0]
            with (raiz / entrada["name"]).open("ab") as f:
                f.write(b"changed")
            with self.assertRaises(ValueError):
                leer_verificado(raiz, entrada)


if __name__ == "__main__":
    unittest.main()
