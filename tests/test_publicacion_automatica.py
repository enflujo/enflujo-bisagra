"""Versionado en repositorios temporales y publicación sin archivos parciales."""

import hashlib
import json
import shutil
import subprocess
import tempfile
import tomllib
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from herramientas import publicar_release, versionar
from herramientas.destinos import PAQUETES


def fuentes(raiz):
    (raiz / "bisagra").mkdir()
    (raiz / "pyproject.toml").write_text(
        '[project]\nname = "bisagra"\nversion = "0.1.0"\n', encoding="utf-8"
    )
    (raiz / "bisagra/__init__.py").write_bytes(b"__version__ = '0.1.0'\r\n")
    (raiz / "README.md").write_text(
        "bisagra 0.1.0: bisagra-0.1.0-windows-x64.zip\n", encoding="utf-8"
    )
    (raiz / "CHANGELOG.md").write_text(
        "# Cambios\n\n## 0.1.0 — preparada\n\n- Primera entrega.\n", encoding="utf-8"
    )


class VersionAutomaticaTests(unittest.TestCase):
    def test_incrementos_y_controles_del_commit(self):
        self.assertEqual(versionar.siguiente("0.1.9", "patch"), "0.1.10")
        self.assertEqual(versionar.siguiente("0.1.9", "minor"), "0.2.0")
        self.assertEqual(versionar.siguiente("0.1.9", "major"), "1.0.0")
        self.assertEqual(versionar.incremento("Corrige la exportación"), "patch")
        self.assertEqual(versionar.incremento("[MINOR] Agrega una opción"), "minor")
        self.assertIsNone(versionar.incremento("[skip release] Ajusta documentación"))
        self.assertEqual(versionar.incremento("[skip release] Versión preparada", "minor"), "minor")
        for texto in ("[major] [minor]", "[skip release] [patch]"):
            with self.assertRaises(ValueError):
                versionar.incremento(texto)
        for texto in ("0.1", "01.2.3", "v0.1.0", "0.1.0\ncomando"):
            with self.assertRaises(ValueError):
                versionar.numero(texto)

    def test_archivos_y_notas_coinciden_y_conservan_finales_de_linea(self):
        with tempfile.TemporaryDirectory() as d:
            raiz = Path(d)
            fuentes(raiz)
            versionar.actualizar(
                raiz, "0.1.1", ["Corrige la exportación [patch]"], fecha="2026-12-07"
            )
            self.assertEqual(
                tomllib.loads((raiz / "pyproject.toml").read_text())["project"]["version"], "0.1.1"
            )
            self.assertEqual(
                (raiz / "bisagra/__init__.py").read_bytes(), b'__version__ = "0.1.1"\r\n'
            )
            self.assertNotIn("0.1.0", (raiz / "README.md").read_text())
            notas = versionar.notas(raiz, "enflujo/enflujo-bisagra")
            for archivo in ("windows-x64.zip", "macos-arm64.dmg", "macos-x86_64.dmg"):
                self.assertIn("/v0.1.1/bisagra-0.1.1-" + archivo, notas)
            self.assertIn("Corrige la exportación", notas)
            self.assertNotIn("[patch]", notas)

    def test_no_modifica_archivos_si_la_identidad_no_coincide(self):
        with tempfile.TemporaryDirectory() as d:
            raiz = Path(d)
            fuentes(raiz)
            (raiz / "bisagra/__init__.py").write_text("__version__ = '0.0.9'\n")
            antes = {p: p.read_bytes() for p in raiz.rglob("*") if p.is_file()}
            with self.assertRaises(ValueError):
                versionar.actualizar(raiz, "0.1.1", [])
            self.assertTrue(all(p.read_bytes() == datos for p, datos in antes.items()))

    def test_versionado_conserva_las_comillas_del_estilo_del_proyecto(self):
        with tempfile.TemporaryDirectory() as temporal:
            raiz = Path(temporal)
            fuentes(raiz)
            nucleo = raiz / "bisagra/__init__.py"
            nucleo.write_bytes(b'__version__ = "0.1.0"\n')
            versionar.actualizar(raiz, "0.2.0", ["Compatibilidad"])
            self.assertEqual(nucleo.read_bytes(), b'__version__ = "0.2.0"\n')


@unittest.skipUnless(shutil.which("git"), "Git requerido para los repositorios de prueba")
class GitVersionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.raiz = Path(self.tmp.name) / "trabajo"
        self.raiz.mkdir()
        fuentes(self.raiz)
        self.remoto = Path(self.tmp.name) / "remoto.git"
        versionar.git(self.raiz, "init", "--initial-branch=main")
        versionar.git(self.raiz, "config", "user.name", "Prueba")
        versionar.git(self.raiz, "config", "user.email", "prueba@example.invalid")
        versionar.git(self.raiz, "add", ".")
        self.commit("Primera entrega")
        versionar.git(self.raiz, "init", "--bare", str(self.remoto))
        versionar.git(self.raiz, "remote", "add", "origin", str(self.remoto))
        versionar.git(self.raiz, "tag", "v0.0.1")
        versionar.git(self.raiz, "push", "-u", "origin", "main", "--tags")

    def commit(self, mensaje):
        versionar.git(self.raiz, "commit", "--allow-empty", "-m", mensaje)

    def test_push_atomico_y_reintento_sin_otra_version(self):
        resultado = versionar.preparar(self.raiz, "100", enviar=True)
        self.assertEqual(resultado["version"], "0.1.1")
        self.assertEqual(
            versionar.git(self.remoto, "rev-parse", "refs/heads/main"), resultado["revision"]
        )
        self.assertEqual(
            versionar.git(self.remoto, "rev-parse", "refs/tags/v0.1.1"), resultado["revision"]
        )
        self.assertEqual(versionar.preparar(self.raiz, "100", enviar=True), resultado)
        self.assertEqual(versionar.git(self.raiz, "rev-parse", "HEAD"), resultado["revision"])

    def test_otro_push_incrementa_la_version_y_registra_el_cambio(self):
        versionar.preparar(self.raiz, "100", enviar=True)
        self.commit("[minor] Agrega revisión temporal")
        versionar.git(self.raiz, "push", "origin", "main")
        resultado = versionar.preparar(self.raiz, "101", enviar=True)
        self.assertEqual(resultado["version"], "0.2.0")
        historia = (self.raiz / "CHANGELOG.md").read_text(encoding="utf-8")
        self.assertIn("Agrega revisión temporal", historia.split("## 0.1.1")[0])
        self.assertNotIn("chore(release):", historia)

    def test_skip_y_checkout_antiguo_no_crean_version(self):
        self.commit("[skip release] Actualiza instrucciones")
        self.assertEqual(versionar.preparar(self.raiz, "200"), {"publicar": "false"})
        self.commit("Otro cambio sin subir")
        self.assertEqual(versionar.preparar(self.raiz, "201"), {"publicar": "false"})
        self.assertEqual(versionar.git(self.raiz, "tag", "--list", "v0.1.1"), "")

    def test_si_otro_push_se_adelanta_no_se_sobrescribe_main_ni_se_sube_la_etiqueta(self):
        ejecutar = versionar.git
        anterior = ejecutar(self.raiz, "rev-parse", "HEAD")

        def con_otro_push(raiz, *args):
            if args[:2] == ("push", "--atomic"):
                otro = ejecutar(
                    self.raiz,
                    "commit-tree",
                    anterior + "^{tree}",
                    "-p",
                    anterior,
                    "-m",
                    "Cambio concurrente",
                )
                ejecutar(self.raiz, "push", "origin", otro + ":refs/heads/main")
            return ejecutar(raiz, *args)

        with patch.object(versionar, "git", side_effect=con_otro_push):
            with self.assertRaises(subprocess.CalledProcessError):
                versionar.preparar(self.raiz, "300", enviar=True)
        self.assertEqual(
            ejecutar(self.remoto, "log", "-1", "--format=%s", "main"), "Cambio concurrente"
        )
        self.assertEqual(ejecutar(self.remoto, "tag", "--list", "v0.1.1"), "")


class PublicarReleaseTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.raiz = Path(self.tmp.name)
        fuentes(self.raiz)
        self.descargas = self.raiz / "descargas"
        self.descargas.mkdir()
        for carpeta, sufijo in PAQUETES:
            destino = self.descargas / carpeta
            destino.mkdir(exist_ok=True)
            archivo = destino / ("bisagra-0.1.0-" + sufijo)
            archivo.write_bytes(carpeta.encode())
            archivo.with_name(archivo.name + ".sha256").write_text(
                hashlib.sha256(archivo.read_bytes()).hexdigest() + "  " + archivo.name + "\n",
                encoding="ascii",
            )
        (self.descargas / "windows/bisagra-0.1.0-fuentes.zip").write_bytes(b"fuentes")

    def test_huellas_corruptas_o_descarga_ausente_impiden_publicar(self):
        archivo = self.descargas / "intel/bisagra-0.1.0-macos-x86_64.dmg"
        archivo.write_bytes(b"cambiado")
        with patch.object(publicar_release.subprocess, "run") as gh:
            with self.assertRaises(ValueError):
                publicar_release.publicar(self.raiz, self.descargas, "enflujo/enflujo-bisagra")
            gh.assert_not_called()
        archivo.unlink()
        with self.assertRaises(FileNotFoundError):
            publicar_release.comprobar(self.descargas, "0.1.0")

    def test_fallo_de_carga_deja_borrador_sin_publicar(self):
        with patch.object(
            publicar_release.subprocess,
            "run",
            side_effect=[
                SimpleNamespace(returncode=1),
                SimpleNamespace(returncode=0),
                subprocess.CalledProcessError(1, "upload"),
            ],
        ) as gh:
            with self.assertRaises(subprocess.CalledProcessError):
                publicar_release.publicar(self.raiz, self.descargas, "enflujo/enflujo-bisagra")
        comandos = [c.args[0] for c in gh.call_args_list]
        self.assertIn("--draft", comandos[1])
        self.assertFalse(any(c[2] == "edit" for c in comandos))

    def test_publica_solo_despues_de_cargar_los_tres_sistemas(self):
        with patch.object(
            publicar_release.subprocess,
            "run",
            side_effect=[SimpleNamespace(returncode=1)] + [SimpleNamespace(returncode=0)] * 3,
        ) as gh:
            publicar_release.publicar(self.raiz, self.descargas, "enflujo/enflujo-bisagra")
        comandos = [c.args[0] for c in gh.call_args_list]
        self.assertEqual([c[2] for c in comandos], ["view", "create", "upload", "edit"])
        for sufijo in ("windows-x64.zip", "macos-arm64.dmg", "macos-x86_64.dmg"):
            self.assertTrue(any(p.endswith(sufijo) for p in comandos[2]))
        self.assertIn("--draft=false", comandos[-1])
        self.assertIn("--prerelease=false", comandos[-1])
        self.assertIn("--latest=true", comandos[-1])
        self.assertEqual(
            len((self.descargas / "SHA256SUMS.txt").read_text().splitlines()), len(PAQUETES) + 1
        )

    def test_no_publica_una_entrega_multiplataforma_sin_flatpak_arm64(self):
        (self.descargas / "linux-arm64/bisagra-0.1.0-linux-arm64.flatpak").unlink()
        with patch.object(publicar_release.subprocess, "run") as gh:
            with self.assertRaises(FileNotFoundError):
                publicar_release.publicar(self.raiz, self.descargas, "enflujo/enflujo-bisagra")
            gh.assert_not_called()

    def test_prueba_es_pre_release_incluso_en_version_uno(self):
        for version in ("0.1.0", "1.0.0"):
            with (
                self.subTest(version=version),
                patch.object(
                    publicar_release.subprocess,
                    "run",
                    side_effect=[SimpleNamespace(returncode=1)]
                    + [SimpleNamespace(returncode=0)] * 3,
                ) as gh,
            ):
                # La clasificación depende de la elección explícita, no del primer número.
                with (
                    patch.object(publicar_release, "comprobar", return_value=[]),
                    patch.object(
                        publicar_release, "notas", return_value="Notas de prueba"
                    ) as notas,
                    patch.object(
                        publicar_release.tomllib,
                        "loads",
                        return_value={"project": {"version": version}},
                    ),
                ):
                    publicar_release.publicar(
                        self.raiz, self.descargas, "enflujo/enflujo-bisagra", prueba=True
                    )
                notas.assert_called_once_with(self.raiz, "enflujo/enflujo-bisagra", prueba=True)
                comandos = [c.args[0] for c in gh.call_args_list]
                self.assertIn(f"Bisagra {version} — prueba", comandos[1])
                self.assertIn("--prerelease=true", comandos[-1])
                self.assertIn("--latest=false", comandos[-1])

    def test_no_reemplaza_una_release_ya_publicada(self):
        respuesta = SimpleNamespace(
            returncode=0, stdout=json.dumps({"isDraft": False, "tagName": "v0.1.0"})
        )
        with patch.object(publicar_release.subprocess, "run", return_value=respuesta) as gh:
            publicar_release.publicar(self.raiz, self.descargas, "enflujo/enflujo-bisagra")
            self.assertEqual(gh.call_count, 1)

    def test_un_borrador_se_puede_completar_sin_crear_otra_release(self):
        respuesta = SimpleNamespace(
            returncode=0, stdout=json.dumps({"isDraft": True, "tagName": "v0.1.0"})
        )
        with patch.object(
            publicar_release.subprocess,
            "run",
            side_effect=[respuesta, SimpleNamespace(returncode=0), SimpleNamespace(returncode=0)],
        ) as gh:
            publicar_release.publicar(self.raiz, self.descargas, "enflujo/enflujo-bisagra")
        self.assertEqual([c.args[0][2] for c in gh.call_args_list], ["view", "upload", "edit"])


if __name__ == "__main__":
    unittest.main()
