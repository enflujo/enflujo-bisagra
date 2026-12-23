"""Compila las herramientas de video fijadas, con sus fuentes y licencias.

Requiere un shell POSIX, make, GCC/Clang, NASM y pkg-config. En Windows se
ejecuta desde MSYS2 UCRT64, usando el Python de desarrollo de bisagra.
"""

import argparse
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import tarfile
import urllib.request
from pathlib import Path

FUENTES = {
    "ffmpeg": {
        "archivo": "ffmpeg-9.1.tar.xz",
        "url": "https://ffmpeg.org/releases/ffmpeg-9.1.tar.xz",
        "sha256": "1a4d394ae63d190a526cd052eb4415c156b5c5e2df37efab41a7de0b8fde2433",
    },
    "x264": {
        "archivo": "x264-31e19f9.tar.gz",
        "url": "https://codeload.github.com/mirror/x264/tar.gz/31e19f92f00c7003fa115047ce50978bc98c3a0d",
        "sha256": "d053c9d86988d6bc78237ca5205865c5ddf99c98ef4cd9927eec8f6d388f6dd9",
    },
    "nv-codec-headers": {
        "archivo": "nv-codec-headers-13.0.19.0.tar.gz",
        "url": "https://codeload.github.com/FFmpeg/nv-codec-headers/tar.gz/refs/tags/n13.0.19.0",
        "sha256": "86d15d1a7c0ac73a0eafdfc57bebfeba7da8264595bf531cf4d8db1c22940116",
    },
}
VERSION = "9.1"
RECETA = 2
RAIZ = Path(__file__).resolve().parents[1]


def sha256(archivo):
    with Path(archivo).open("rb") as entrada:
        return hashlib.file_digest(entrada, "sha256").hexdigest()


def verificar(carpeta):
    """Rechaza resultados incompletos, alterados o de otra receta/plataforma."""
    carpeta = Path(carpeta)
    datos = json.loads((carpeta / "VERSION.json").read_text(encoding="utf-8"))
    if (
        datos["version"] != VERSION
        or datos["receta"] != RECETA
        or datos["sistema"] != sys.platform
        or datos["arquitectura"] != platform.machine().lower()
        or datos["fuentes"] != FUENTES
    ):
        raise ValueError("La compilación de FFmpeg no coincide con la receta fijada.")
    extension = ".exe" if sys.platform == "win32" else ""
    for nombre in ("ffmpeg", "ffprobe"):
        relativa = "bin/" + nombre + extension
        if sha256(carpeta / relativa) != datos["binarios"][relativa]:
            raise ValueError(f"Se modificó {nombre}; vuelve a compilar FFmpeg.")
    for fuente in FUENTES.values():
        if sha256(carpeta / "fuentes" / fuente["archivo"]) != fuente["sha256"]:
            raise ValueError("Las fuentes incluidas no coinciden con la receta.")
    return datos


def incluir_avisos(salida):
    """Conserva los avisos de cabeceras y del runtime de los ejecutables Windows."""
    if sys.platform != "win32":
        return
    avisos = salida / "licencias/runtime-windows"
    avisos.mkdir(parents=True, exist_ok=True)
    for archivo in (RAIZ / "herramientas/licencias").glob("*.txt"):
        shutil.copy2(archivo, avisos / archivo.name)
    # Las cabeceras NVENC llevan sus permisos y copyright dentro del archivo.
    with tarfile.open(salida / "fuentes" / FUENTES["nv-codec-headers"]["archivo"]) as tar:
        destino = salida / "licencias/nv-codec-headers"
        destino.mkdir(parents=True, exist_ok=True)
        for archivo in tar:
            if archivo.isfile() and archivo.name.endswith(".h"):
                (destino / Path(archivo.name).name).write_bytes(tar.extractfile(archivo).read())


def construir():
    if sys.platform not in ("win32", "darwin", "linux"):
        raise SystemExit("Construye FFmpeg en Windows, macOS o Linux.")
    trabajo = RAIZ / "results/ffmpeg"
    salida = trabajo / "video"
    if (salida / "VERSION.json").is_file():
        verificar(salida)
        incluir_avisos(salida)
        return salida
    herramientas = ["sh", "make", "cc", "pkg-config"]
    if platform.machine().lower() in ("amd64", "x86_64"):
        herramientas.append("nasm")
    for herramienta in herramientas:
        if not shutil.which(herramienta):
            raise SystemExit(f"Falta {herramienta}. Consulta docs/FFMPEG.md.")
    fuentes = trabajo / "fuentes"
    fuentes.mkdir(parents=True, exist_ok=True)
    prefijo = (trabajo / "prefijo").resolve().as_posix()
    entorno = os.environ.copy()
    if sys.platform == "darwin":
        # Las dos bibliotecas se compilan para Monterey, también en un runner nuevo.
        entorno["MACOSX_DEPLOYMENT_TARGET"] = "12.0"
        for clave in ("CFLAGS", "LDFLAGS"):
            entorno[clave] = entorno.get(clave, "") + " -mmacosx-version-min=12.0"
    temporales = trabajo / "tmp"
    temporales.mkdir(parents=True, exist_ok=True)
    entorno["TMPDIR"] = temporales.resolve().as_posix()
    entorno["PKG_CONFIG_PATH"] = prefijo + "/lib/pkgconfig"
    entorno["PKG_CONFIG_LIBDIR"] = entorno["PKG_CONFIG_PATH"]
    comandos = []

    def ejecutar(args, cwd):
        comandos.append({"carpeta": cwd.name, "argumentos": args})
        subprocess.run(args, cwd=cwd, env=entorno, check=True)

    directorios = {}
    for nombre, fuente in FUENTES.items():
        archivo = fuentes / fuente["archivo"]
        if not archivo.exists():
            with urllib.request.urlopen(fuente["url"], timeout=120) as respuesta:
                with archivo.open("wb") as destino:
                    shutil.copyfileobj(respuesta, destino)
        if sha256(archivo) != fuente["sha256"]:
            raise ValueError(f"SHA-256 incorrecto: {archivo}. No se compila.")
        carpeta = trabajo / "construccion" / nombre
        carpeta.mkdir(parents=True, exist_ok=True)
        with tarfile.open(archivo) as tar:
            tar.extractall(carpeta, filter="data")
        directorios[nombre] = next(p for p in carpeta.iterdir() if p.is_dir())
    trabajos = str(min(8, os.cpu_count() or 2))
    opciones_x264 = [
        "sh",
        "configure",
        "--prefix=" + prefijo,
        "--enable-static",
        "--disable-cli",
        "--enable-pic",
        "--disable-opencl",
    ]
    if sys.platform == "win32":
        opciones_x264 += ["--host=x86_64-w64-mingw32"]
    ejecutar(opciones_x264, directorios["x264"])
    ejecutar(["make", "-j" + trabajos], directorios["x264"])
    ejecutar(["make", "install"], directorios["x264"])
    if sys.platform == "win32":
        ejecutar(
            ["make", "install", "PREFIX=" + prefijo, "OS=Windows"], directorios["nv-codec-headers"]
        )
    opciones = [
        "sh",
        "configure",
        "--prefix=" + prefijo,
        "--disable-autodetect",
        "--disable-shared",
        "--enable-static",
        "--enable-gpl",
        "--enable-libx264",
        "--disable-ffplay",
        "--disable-doc",
        "--disable-debug",
        "--disable-network",
        "--pkg-config-flags=--static",
    ]
    if sys.platform == "win32":
        opciones += [
            "--target-os=mingw32",
            "--arch=x86_64",
            "--enable-ffnvcodec",
            "--enable-nvenc",
            "--extra-ldflags=-static",
        ]
    ejecutar(opciones, directorios["ffmpeg"])
    ejecutar(["make", "-j" + trabajos, "V=1"], directorios["ffmpeg"])
    (salida / "bin").mkdir(parents=True, exist_ok=True)
    extension = ".exe" if sys.platform == "win32" else ""
    binarios = {}
    for nombre in ("ffmpeg", "ffprobe"):
        relativa = "bin/" + nombre + extension
        shutil.copy2(directorios["ffmpeg"] / (nombre + extension), salida / relativa)
        binarios[relativa] = sha256(salida / relativa)
    (salida / "fuentes").mkdir(parents=True, exist_ok=True)
    for fuente in FUENTES.values():
        shutil.copy2(fuentes / fuente["archivo"], salida / "fuentes" / fuente["archivo"])
    for nombre, carpeta in directorios.items():
        avisos = salida / "licencias" / nombre
        avisos.mkdir(parents=True, exist_ok=True)
        for archivo in carpeta.iterdir():
            if archivo.is_file() and archivo.name.startswith(("COPYING", "LICENSE")):
                shutil.copy2(archivo, avisos / archivo.name)
    incluir_avisos(salida)
    datos = dict(
        version=VERSION,
        receta=RECETA,
        sistema=sys.platform,
        arquitectura=platform.machine().lower(),
        fuentes=FUENTES,
        binarios=binarios,
        comandos=comandos,
    )
    (salida / "VERSION.json").write_text(
        json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    verificar(salida)
    return salida


def main():
    argparse.ArgumentParser(description=__doc__).parse_args()
    print(construir())


if __name__ == "__main__":
    main()
