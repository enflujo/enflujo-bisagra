"""Prueba la aplicación distribuida sin Python ni FFmpeg de desarrollo en PATH."""

import json
import os
import platform
import subprocess
import sys
import tarfile
import tempfile
import tomllib
import zipfile
from contextlib import contextmanager
from pathlib import Path

from bisagra_escritorio.estabilizacion import firma_estimacion

from .construir_ffmpeg import VERSION


@contextmanager
def ejecutable_distribuido(raiz, carpeta):
    version = tomllib.loads((raiz / "pyproject.toml").read_text(encoding="utf-8"))["project"][
        "version"
    ]
    if sys.platform == "win32":
        archivo = raiz / "dist" / f"bisagra-{version}-windows-x64.zip"
        with zipfile.ZipFile(archivo) as paquete:
            paquete.extractall(carpeta)
        yield carpeta / "bisagra/bisagra.exe"
    elif sys.platform == "darwin":
        imagen = raiz / "dist" / f"bisagra-{version}-macos-{platform.machine()}.dmg"
        montaje = carpeta / "volumen"
        subprocess.run(["hdiutil", "verify", str(imagen)], check=True)
        subprocess.run(
            [
                "hdiutil",
                "attach",
                "-readonly",
                "-nobrowse",
                "-mountpoint",
                str(montaje),
                str(imagen),
            ],
            check=True,
        )
        try:
            # Probar una copia como la que arrastra el usuario a Aplicaciones.
            app = carpeta / "bisagra.app"
            subprocess.run(["ditto", str(montaje / "bisagra.app"), str(app)], check=True)
            subprocess.run(["codesign", "--verify", "--deep", "--strict", str(app)], check=True)
            yield app / "Contents/MacOS/bisagra"
        finally:
            subprocess.run(["hdiutil", "detach", str(montaje)], check=True)
    elif sys.platform == "linux":
        arquitectura = {"aarch64": "arm64", "x86_64": "x86_64"}[platform.machine()]
        archivo = raiz / "dist" / f"bisagra-{version}-linux-{arquitectura}.tar.gz"
        with tarfile.open(archivo) as paquete:
            paquete.extractall(carpeta, filter="data")
        yield carpeta / "bisagra/bisagra"
    else:
        raise RuntimeError("La verificación requiere Windows, macOS o Linux.")


def main():
    raiz = Path(__file__).resolve().parents[1]
    informe = raiz / "results/publicacion/portable_verificado.json"
    informe.parent.mkdir(parents=True, exist_ok=True)
    informe.unlink(missing_ok=True)
    with tempfile.TemporaryDirectory() as temporal:
        carpeta = Path(temporal)
        entorno = os.environ.copy()
        if sys.platform == "win32":
            sistema = os.environ["SystemRoot"]
            entorno["PATH"] = str(Path(sistema) / "System32") + os.pathsep + sistema
            entorno["LOCALAPPDATA"] = str(carpeta / "datos")
            entorno["APPDATA"] = str(carpeta / "configuracion")
        else:
            entorno["PATH"] = "/usr/bin:/bin:/usr/sbin:/sbin"
            entorno["HOME"] = str(carpeta / "usuario")
            Path(entorno["HOME"]).mkdir()
        for clave in ("PYTHONPATH", "PYTHONHOME"):
            entorno.pop(clave, None)
        with ejecutable_distribuido(raiz, carpeta) as ejecutable:
            subprocess.run(
                [str(ejecutable), "--verificar-paquete", str(informe)],
                cwd=carpeta,
                env=entorno,
                check=True,
                timeout=300,
            )
    resultado = json.loads(informe.read_text(encoding="utf-8"))
    comprobar_resultado(resultado)


def comprobar_resultado(resultado):
    """Exige las mismas funciones en el paquete nativo y en el sandbox Flatpak."""
    assert (
        resultado.get("congelada")
        and resultado.get("interfaz")
        and resultado.get("analisis")
        and resultado.get("reanudacion")
        and resultado.get("video", {}).get("incluida")
        and resultado.get("video", {}).get("lote")
    ), resultado
    assert (
        resultado.get("nombre") == "bisagra" and resultado.get("formato_proyecto") == ".bisagra"
    ), resultado
    assert resultado["firma_motor"] == firma_estimacion(), (
        "La firma del motor empaquetado difiere de los fuentes."
    )
    assert resultado["video"]["perfiles"] == ["h264", "prores422hq", "prores4444"], resultado
    for nombre in ("ffmpeg", "ffprobe"):
        assert resultado["video"]["versiones"][nombre].startswith(
            nombre + " version " + VERSION + " "
        ), resultado
    print(
        "Aplicación distribuida verificada: interfaz, análisis, reanudación, motor y video incluido."
    )


if __name__ == "__main__":
    main()
