"""Actualizaciones verificadas, paquetes hostiles y conservación de la instalación."""

import hashlib
import io
import json
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from PySide6.QtWidgets import QApplication, QLabel, QMessageBox

from bisagra import __version__
from bisagra_escritorio import actualizaciones as a
from bisagra_escritorio.aplicacion import Ventana
from bisagra_escritorio.interfaz import aplicar_estilo


def publicacion(version, experimental=False, completa=True):
    nombre = f"bisagra-{version}-windows-x64.zip"
    nombres = [nombre, nombre + ".sha256"] if completa else [nombre]
    return {
        "tag_name": "v" + version,
        "prerelease": experimental,
        "assets": [
            {
                "name": n,
                "state": "uploaded",
                "browser_download_url": f"{a.REPOSITORIO}/releases/download/v{version}/{n}",
            }
            for n in nombres
        ],
    }


class Actualizacion(unittest.TestCase):
    def test_version_inicial_solo_recibe_normales_y_paquetes_completos(self):
        publicaciones = [
            publicacion("0.2.0"),
            publicacion("0.10.0"),
            publicacion("0.11.0", completa=False),
            publicacion("0.12.0", experimental=True),
            dict(publicacion("0.13.0"), draft=True),
            publicacion("0.1.1"),
        ]
        elegida = a.seleccionar(publicaciones, "0.1.1", "windows-x64.zip")
        self.assertEqual(elegida["version"], "0.10.0")
        self.assertTrue(elegida["cambios"].endswith("v0.1.1...v0.10.0"))
        self.assertIsNone(a.seleccionar(publicaciones, "1.0.0", "windows-x64.zip"))

    def test_estables_no_reciben_experimentales_ni_enlaces_ajenos(self):
        publicaciones = [publicacion("2.0.0", True), publicacion("1.0.1", False)]
        self.assertEqual(
            a.seleccionar(publicaciones, "1.0.0", "windows-x64.zip")["version"], "1.0.1"
        )
        publicaciones[1]["assets"][0]["browser_download_url"] = "https://otro.example/app.zip"
        self.assertIsNone(a.seleccionar(publicaciones, "1.0.0", "windows-x64.zip"))

    def test_no_actualizar_fuentes(self):
        with patch.object(a.sys, "frozen", False, create=True):
            with self.assertRaisesRegex(ValueError, "código fuente"):
                a.instalacion()

    def test_zip_rechaza_escape_y_enlaces(self):
        with tempfile.TemporaryDirectory() as temporal:
            raiz = Path(temporal)
            for nombre in ("bisagra/../../fuera", "../fuera", "bisagra/C:/fuera", "bisagra\\fuera"):
                with self.subTest(nombre=nombre):
                    with zipfile.ZipFile(raiz / "a.zip", "w") as salida:
                        entrada = zipfile.ZipInfo()
                        entrada.filename = nombre
                        salida.writestr(entrada, "contenido")
                    with self.assertRaises(ValueError):
                        a.extraer_zip(raiz / "a.zip", raiz / "salida")
            with zipfile.ZipFile(raiz / "a.zip", "w") as salida:
                enlace = zipfile.ZipInfo("bisagra/enlace")
                enlace.external_attr = 0o120777 << 16
                salida.writestr(enlace, "/fuera")
            with self.assertRaises(ValueError):
                a.extraer_zip(raiz / "a.zip", raiz / "salida")
            self.assertFalse((raiz / "salida").exists())

    def test_reemplazo_y_restauracion_ante_error(self):
        with tempfile.TemporaryDirectory() as temporal:
            raiz = Path(temporal)
            destino, nueva, respaldo = (raiz / n for n in ("instalada", "nueva", "anterior"))
            destino.mkdir()
            (destino / "version").write_text("anterior")
            with self.assertRaises(FileNotFoundError):
                a.reemplazar(nueva, destino, respaldo)
            self.assertEqual((destino / "version").read_text(), "anterior")
            nueva.mkdir()
            (nueva / "version").write_text("nueva")
            a.reemplazar(nueva, destino, respaldo)
            self.assertEqual((destino / "version").read_text(), "nueva")
            self.assertEqual((respaldo / "version").read_text(), "anterior")

    def test_descarga_corrupta_o_cancelada_no_toca_instalacion(self):
        with tempfile.TemporaryDirectory() as temporal:
            destino = Path(temporal) / "instalada"
            destino.mkdir()
            (destino / "version").write_text("anterior")
            publicacion = {"nombre": "bisagra-0.2.0-windows-x64.zip", "url": "https://ejemplo"}
            for cancelada in (False, True):
                evento = threading.Event()
                if cancelada:
                    evento.set()

                def respuesta(url):
                    datos = (
                        f"{hashlib.sha256(b'correcto').hexdigest()}  {publicacion['nombre']}".encode()
                        if url.endswith(".sha256")
                        else b"incorrecto"
                    )
                    archivo = io.BytesIO(datos)
                    archivo.headers = {}
                    return archivo

                with (
                    patch.object(a, "instalacion", return_value=destino),
                    patch.object(a, "abrir_url", respuesta),
                ):
                    with self.assertRaises(ValueError):
                        a.preparar(publicacion, lambda *args: None, evento)
                self.assertEqual(list(Path(temporal).iterdir()), [destino])
                self.assertEqual((destino / "version").read_text(), "anterior")

    def test_extraer_aplicacion_completa(self):
        with tempfile.TemporaryDirectory() as temporal:
            raiz = Path(temporal)
            with zipfile.ZipFile(raiz / "a.zip", "w") as salida:
                salida.writestr("bisagra/bisagra.exe", b"exe")
                salida.writestr("bisagra/_internal/biblioteca", b"datos")
            self.assertEqual(
                a.extraer_zip(raiz / "a.zip", raiz / "salida"), raiz / "salida/bisagra"
            )

    def test_ayudante_instala_y_reabre_el_proyecto(self):
        with tempfile.TemporaryDirectory() as temporal:
            raiz = Path(temporal)
            trabajo = raiz / ".bisagra-actualizacion-prueba"
            trabajo.mkdir()
            destino = raiz / "instalada"
            nueva = trabajo / "bisagra"
            destino.mkdir()
            nueva.mkdir()
            (destino / "version").write_text("anterior")
            (nueva / "version").write_text("nueva")
            (trabajo / "instalar").touch()
            plan = {
                "trabajo": str(trabajo),
                "destino": str(destino),
                "nueva": str(nueva),
                "pid": 123,
                "proyecto": str(raiz / "película.bisagra"),
            }
            ruta = trabajo / "plan.json"
            ruta.write_text(json.dumps(plan), encoding="utf-8")
            with (
                patch.object(a, "esperar_proceso") as esperar,
                patch.object(a.subprocess, "Popen") as abrir,
            ):
                a.aplicar(ruta)
                esperar.assert_called_once_with(123)
                self.assertIn("--abrir-proyecto", abrir.call_args.args[0])
                self.assertIn(plan["proyecto"], abrir.call_args.args[0])
            self.assertEqual((destino / "version").read_text(), "nueva")
            self.assertEqual((trabajo / "version-anterior/version").read_text(), "anterior")

    def test_ayudante_restaura_si_no_puede_reabrir(self):
        with tempfile.TemporaryDirectory() as temporal:
            raiz = Path(temporal)
            trabajo = raiz / ".bisagra-actualizacion-prueba"
            trabajo.mkdir()
            destino = raiz / "instalada"
            nueva = trabajo / "bisagra"
            destino.mkdir()
            nueva.mkdir()
            (destino / "version").write_text("anterior")
            (nueva / "version").write_text("nueva")
            (trabajo / "instalar").touch()
            ruta = trabajo / "plan.json"
            ruta.write_text(
                json.dumps(
                    {
                        "trabajo": str(trabajo),
                        "destino": str(destino),
                        "nueva": str(nueva),
                        "pid": 123,
                    }
                ),
                encoding="utf-8",
            )
            with (
                patch.object(a, "esperar_proceso"),
                patch.object(a.subprocess, "Popen", side_effect=OSError("no se pudo iniciar")),
                patch.object(QMessageBox, "critical") as aviso,
            ):
                a.aplicar(ruta)
                aviso.assert_called_once()
            self.assertEqual((destino / "version").read_text(), "anterior")


class InterfazActualizaciones(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        aplicar_estilo(cls.app)

    def setUp(self):
        with patch.object(Ventana, "iniciar_tarea"):
            self.ventana = Ventana()
        self.control = self.ventana.actualizaciones

    def tearDown(self):
        self.ventana.close()
        self.ventana.deleteLater()
        self.app.processEvents()

    def test_version_visible_y_sin_red_al_construir_ventana(self):
        self.assertEqual(self.app.applicationVersion(), __version__)
        self.assertIsNone(self.control.tarea)
        textos = [etiqueta.text() for etiqueta in self.ventana.findChildren(QLabel)]
        self.assertIn(f"bisagra · {__version__}", textos)
        self.assertTrue(any("Versión instalada: " + __version__ in t for t in textos))

    def test_cancelar_guardado_no_lanza_ayudante(self):
        self.control.plan = {"trabajo": "no-usar"}
        self.ventana.fuente.setText("originales")
        with (
            patch.object(QMessageBox, "question", return_value=QMessageBox.Yes),
            patch.object(self.ventana, "guardar_proyecto", return_value=False),
            patch.object(a, "lanzar") as lanzar,
        ):
            self.control.reiniciar()
            lanzar.assert_not_called()

    def test_cierre_rechazado_no_autoriza_instalacion(self):
        with tempfile.TemporaryDirectory() as temporal:
            self.control.plan = {"trabajo": temporal}
            with (
                patch.object(QMessageBox, "question", return_value=QMessageBox.Yes),
                patch.object(self.ventana, "close", return_value=False),
                patch.object(a, "lanzar") as lanzar,
            ):
                self.control.reiniciar()
                lanzar.return_value.terminate.assert_called_once()
                self.assertFalse((Path(temporal) / "instalar").exists())

    def test_cierre_aceptado_autoriza_instalacion(self):
        with tempfile.TemporaryDirectory() as temporal:
            self.control.plan = {"trabajo": temporal}
            with (
                patch.object(QMessageBox, "question", return_value=QMessageBox.Yes),
                patch.object(self.ventana, "close", return_value=True),
                patch.object(a, "lanzar"),
            ):
                self.control.reiniciar()
                self.assertTrue((Path(temporal) / "instalar").exists())
