"""El h-flip de captura comparte coordenadas en análisis, visor y entrega."""

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import numpy as np
import tifffile

from bisagra import entrada_salida as io
from bisagra_escritorio import exportacion, previsualizacion


class OrientacionDngTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.raiz = Path(self.tmp.name)
        self.ruta = self.raiz / "00000.dng"
        # TIFF solo para las etiquetas de profundidad e inventario; el lector
        # RAW simulado permite probar sin una cámara ni originales externos.
        mosaico = np.arange(96, dtype=np.uint16).reshape(8, 12) * 512
        tifffile.imwrite(self.ruta, mosaico)
        self.raw = MagicMock()
        self.raw.__enter__.return_value = self.raw
        self.raw.raw_image_visible = mosaico
        self.raw.raw_pattern = np.array([[0, 1], [3, 2]])
        self.raw.num_colors = 3
        self.raw.color_desc = b"RGBG"
        self.raw.sizes = SimpleNamespace(flip=0, pixel_aspect=1)
        self.raw.black_level_per_channel = [0] * 4
        self.raw.white_level = 65535
        self.raw.camera_whitebalance = [1] * 4
        rgb = np.stack([mosaico, mosaico // 2, mosaico // 3], axis=2)

        def revelar(**kw):
            # LibRaw sustituye sizes.flip al recibir user_flip=0.
            self.raw.sizes.flip = kw["user_flip"]
            return rgb[::2, ::2].copy() if kw.get("half_size") else rgb.copy()

        self.raw.postprocess.side_effect = revelar
        self.entrada = io.inventario(self.raiz)[0]
        self.lector = patch.object(io.rawpy, "imread", return_value=self.raw)
        self.lector.start()
        previsualizacion.CACHE.clear()

    def tearDown(self):
        self.lector.stop()
        previsualizacion.CACHE.clear()
        self.tmp.cleanup()

    def leer_rutas(self):
        previsualizacion.CACHE.clear()
        orientacion = self.raw.sizes.flip
        g, meta = io.leer_analisis(self.ruta)
        vista = previsualizacion.color(self.raiz, {"source": self.entrada}, [8, 12])
        self.raw.sizes.flip = orientacion
        lineal = exportacion.leer_lineal(self.ruta, [8, 12])
        self.raw.sizes.flip = orientacion
        color16, _ = io.leer_color_16(self.ruta)
        return (g, vista, lineal, color16), meta

    def test_hflip_se_aplica_una_vez_en_todas_las_rutas(self):
        normales, meta_normal = self.leer_rutas()
        self.raw.sizes.flip = 1
        reflejadas, meta = self.leer_rutas()
        for normal, reflejada in zip(normales, reflejadas):
            np.testing.assert_array_equal(reflejada, normal[:, ::-1])
            self.assertTrue(reflejada.flags.c_contiguous)
        self.assertEqual(meta["original_shape"], [8, 12])
        self.assertEqual(meta["analysis_to_original"], meta_normal["analysis_to_original"])
        self.assertEqual(meta["orientation"], 1)
        self.assertTrue(meta["orientation_applied"])
        # El centro de la primera celda sigue siendo (0.5, 0.5) en la
        # imagen orientada, también después del reflejo.
        np.testing.assert_array_equal(
            np.array(meta["analysis_to_original"]) @ [0, 0, 1], [0.5, 0.5, 1]
        )
        for llamada in self.raw.postprocess.call_args_list:
            self.assertEqual(llamada.kwargs["user_flip"], 0)
        self.raw.sizes.flip = 1
        info = exportacion.inspeccionar_dng(self.ruta)
        self.assertEqual(info["orientation"], 1)
        self.assertTrue(info["orientation_applied"])

    def test_rechazos_identifican_la_condicion(self):
        for atributo, valor, mensaje in (
            ("flip", 6, "flip=6"),
            ("pixel_aspect", 1.5, "píxeles cuadrados"),
        ):
            with self.subTest(atributo=atributo):
                setattr(self.raw.sizes, atributo, valor)
                for leer in (
                    lambda: io.leer_analisis(self.ruta),
                    lambda: io.leer_color_16(self.ruta),
                    lambda: exportacion.leer_lineal(self.ruta, [8, 12]),
                    lambda: previsualizacion.color(
                        self.raiz, {"source": self.entrada}, [8, 12]
                    ),
                ):
                    with self.assertRaisesRegex(ValueError, mensaje):
                        leer()
                setattr(self.raw.sizes, atributo, 0 if atributo == "flip" else 1)

    def test_matrices_anteriores_sin_orientar_requieren_nuevo_analisis(self):
        fila = {"source": self.entrada, "metadata": {"orientation": 1}}
        with self.assertRaisesRegex(ValueError, "crea otro análisis"):
            exportacion.ruta_verificada(self.raiz, fila)
        fila["metadata"]["orientation_applied"] = True
        self.assertEqual(exportacion.ruta_verificada(self.raiz, fila), self.ruta.resolve())

