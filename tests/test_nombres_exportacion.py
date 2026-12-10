"""Reservas de versión entre sesiones, destinos y exportaciones simultáneas."""

import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from bisagra_escritorio import nombres_exportacion as nombres


class NombresExportacionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.raiz = Path(self.tmp.name)
        self.trabajo = self.raiz / "trabajo"
        self.destino = self.raiz / "salidas"
        self.destino.mkdir()
        self.planes = [dict(preset="h264", width=1920, height=1080)]

    def reservar(self, fecha="20261210", destino=None):
        return nombres.reservar(
            self.trabajo, destino or self.destino, "rollo07", fecha, self.planes
        )

    def test_fecha_codec_dimensiones_y_version_al_final_sin_nombre_de_codificador(self):
        esperado = "rollo07_20261210_h264_1920x1080_v001.mp4"
        for preset in ("h264", "h264_nvenc"):
            self.assertEqual(
                nombres.nombre_archivo("rollo07", "20261210", preset, 1920, 1080, 1, ".mp4"),
                esperado,
            )
        self.assertEqual(
            nombres.nombre_archivo(
                "rollo07", "20261210", "prores422hq", 4056, 3040, 3, ".mov", muestra=True
            ),
            "rollo07_muestra_20261210_prores422hq_4056x3040_v003.mov",
        )

    def test_reserva_sin_archivos_y_cambio_de_fecha_y_destino_conservan_secuencia(self):
        self.assertEqual(self.reservar(), 1)
        self.assertEqual(self.reservar(fecha="20261211", destino=self.raiz / "otro_destino"), 2)
        self.assertEqual(nombres.siguiente_version(self.trabajo, self.destino, "rollo07"), 3)
        # Incluso un cierre durante la escritura conserva el número ocupado.
        (self.trabajo / "exportaciones/v003.json").write_text("")
        self.assertEqual(self.reservar(), 4)
        registro = json.loads((self.trabajo / "exportaciones/v004.json").read_text())
        self.assertEqual(registro["version"], 4)
        self.assertEqual(registro["fecha"], "20261210")

    def test_toma_el_maximo_del_destino_y_no_rellena_huecos(self):
        anterior = self.destino / "rollo07_h264_v09.mp4.json"
        anterior.write_text("informe anterior")
        self.assertEqual(self.reservar(), 10)
        anterior.unlink()
        self.assertEqual(self.reservar(), 11)
        (self.destino / "otra_pelicula_20261210_h264_1920x1080_v999.mp4").write_bytes(b"otra")
        self.assertEqual(nombres.siguiente_version(self.trabajo, self.destino, "rollo07"), 12)

    def test_reservas_simultaneas_no_comparten_numero(self):
        with ThreadPoolExecutor(max_workers=8) as grupo:
            versiones = list(grupo.map(lambda _: self.reservar(), range(8)))
        self.assertEqual(sorted(versiones), list(range(1, 9)))
        for version in versiones:
            ruta = self.trabajo / "exportaciones" / f"v{version:03d}.json"
            self.assertEqual(json.loads(ruta.read_text())["version"], version)
