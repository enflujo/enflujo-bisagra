"""Compila rawpy Intel y sus dependencias sin bibliotecas de Homebrew."""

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

from .auditar_binarios import auditar

FUENTES = {
    "jpeg": {
        "archivo": "jpegsrc.v9f.tar.gz",
        "url": "https://www.ijg.org/files/jpegsrc.v9f.tar.gz",
        "sha256": "04705c110cb2469caa79fb71fba3d7bf834914706e9641a4589485c1f832565b",
    },
    "lcms": {
        "archivo": "lcms2-2.17.tar.gz",
        "url": "https://github.com/mm2/Little-CMS/releases/download/lcms2.17/lcms2-2.17.tar.gz",
        "sha256": "d11af569e42a1baa1650d20ad61d12e41af4fead4aa7964a01f93b08b53ab074",
    },
    "jasper": {
        "archivo": "jasper-4.3.1.tar.gz",
        "url": "https://github.com/jasper-software/jasper/releases/download/version-4.3.1/jasper-4.3.1.tar.gz",
        "sha256": "db46f2dd921728a445ecbe278b4e7e4781fd05fded093744474aadb02835f2ec",
    },
}


def extraer(archivo, destino, huella):
    """Verifica las fuentes antes de extraerlas; rechaza rutas y enlaces ajenos."""
    archivo = Path(archivo)
    if hashlib.sha256(archivo.read_bytes()).hexdigest() != huella:
        raise ValueError(f"SHA-256 incorrecto: {archivo.name}.")
    with tarfile.open(archivo) as tar:
        tar.extractall(destino, filter="data")
    carpetas = list(Path(destino).iterdir())
    if len(carpetas) != 1 or not carpetas[0].is_dir():
        raise ValueError("Las fuentes deben contener una única carpeta.")
    return carpetas[0]


def entorno_compilacion(trabajo):
    """Fija arquitectura, SDK mínimo y búsqueda de dependencias de CMake."""
    trabajo = Path(trabajo).resolve()
    prefijo = trabajo / "prefijo"
    herramienta = trabajo / "monterey.cmake"
    ajustes = {
        "CMAKE_OSX_DEPLOYMENT_TARGET": "12.0",
        "CMAKE_OSX_ARCHITECTURES": "x86_64",
        "CMAKE_PREFIX_PATH": prefijo.as_posix(),
        "CMAKE_IGNORE_PREFIX_PATH": "/usr/local;/opt/homebrew",
        "CMAKE_FIND_USE_PACKAGE_REGISTRY": "OFF",
        "CMAKE_FIND_USE_SYSTEM_PACKAGE_REGISTRY": "OFF",
        "JPEG_LIBRARY": (prefijo / "lib/libjpeg.a").as_posix(),
        "JPEG_INCLUDE_DIR": (prefijo / "include").as_posix(),
    }
    trabajo.mkdir(parents=True, exist_ok=True)
    herramienta.write_text(
        "\n".join(f'set({k} {json.dumps(v)} CACHE STRING "" FORCE)' for k, v in ajustes.items())
        + "\n",
        encoding="utf-8",
    )
    entorno = os.environ.copy()
    opciones = "-O2 -fPIC -arch x86_64 -mmacosx-version-min=12.0"
    entorno.update(
        MACOSX_DEPLOYMENT_TARGET="12.0",
        ARCHFLAGS="-arch x86_64",
        CFLAGS=opciones,
        CXXFLAGS=opciones,
        CC="/usr/bin/clang",
        CXX="/usr/bin/clang++",
        CPPFLAGS="",
        LDFLAGS="-arch x86_64 -mmacosx-version-min=12.0",
        CMAKE_TOOLCHAIN_FILE=str(herramienta),
        CMAKE_PREFIX_PATH=str(prefijo),
        PKG_CONFIG_PATH="",
        PKG_CONFIG_LIBDIR=str(prefijo / "lib/pkgconfig"),
        RAWPY_USE_SYSTEM_LIBRAW="0",
        RAWPY_BUILD_GPL_CODE="0",
    )
    return entorno


def construir(raiz):
    """Conserva JPEG DNG, gestión de color y REDCINE, compilados para macOS 12."""
    if sys.platform != "darwin" or platform.machine() != "x86_64":
        raise RuntimeError("Esta receta requiere macOS Intel.")
    raiz = Path(raiz)
    trabajo = raiz / "results/rawpy-macos"
    avisos = trabajo / "avisos"
    fuentes = trabajo / "fuentes"
    fuentes.mkdir(parents=True, exist_ok=True)
    avisos.mkdir(parents=True, exist_ok=True)
    entorno = entorno_compilacion(trabajo)
    prefijo = (trabajo / "prefijo").resolve()
    directorios = {}
    for nombre, fuente in FUENTES.items():
        archivo = fuentes / fuente["archivo"]
        if not archivo.exists():
            with urllib.request.urlopen(fuente["url"], timeout=120) as respuesta:
                with archivo.open("wb") as salida:
                    shutil.copyfileobj(respuesta, salida)
        destino = trabajo / "fuentes-extraidas" / nombre
        destino.mkdir(parents=True, exist_ok=True)
        directorios[nombre] = extraer(archivo, destino, fuente["sha256"])
        shutil.copy2(archivo, avisos / archivo.name)
        for texto in directorios[nombre].iterdir():
            if texto.is_file() and texto.name.lower().startswith(("license", "copying", "readme")):
                shutil.copy2(texto, avisos / f"{nombre}-{texto.name}")

    def ejecutar(args, carpeta):
        subprocess.run(args, cwd=carpeta, env=entorno, check=True)

    for nombre in ("jpeg", "lcms"):
        args = ["sh", "configure", f"--prefix={prefijo}", "--disable-shared", "--enable-static"]
        if nombre == "lcms":
            args.extend(["--without-jpeg", "--without-tiff"])
        ejecutar(args, directorios[nombre])
        ejecutar(["make", "-j3"], directorios[nombre])
        ejecutar(["make", "check"], directorios[nombre])
        ejecutar(["make", "install"], directorios[nombre])
    jasper = trabajo / "jasper-build"
    ejecutar(
        [
            "cmake",
            "-S",
            str(directorios["jasper"].resolve()),
            "-B",
            str(jasper.resolve()),
            f"-DCMAKE_INSTALL_PREFIX={prefijo}",
            "-DCMAKE_INSTALL_LIBDIR=lib",
            "-DCMAKE_BUILD_TYPE=Release",
            "-DJAS_ENABLE_SHARED=OFF",
            "-DJAS_ENABLE_PIC=ON",
            "-DJAS_ENABLE_LIBHEIF=OFF",
            "-DJAS_ENABLE_OPENGL=OFF",
            "-DJAS_ENABLE_DOC=OFF",
            "-DJAS_ENABLE_PROGRAMS=OFF",
        ],
        raiz,
    )
    ejecutar(["cmake", "--build", str(jasper.resolve()), "--parallel", "3"], raiz)
    ejecutar(["cmake", "--install", str(jasper.resolve())], raiz)
    ejecutar(
        [
            sys.executable,
            "-m",
            "pip",
            "install",
            "--no-cache-dir",
            "--no-binary=rawpy",
            "--force-reinstall",
            "--no-deps",
            "rawpy==0.28.0",
        ],
        raiz,
    )
    import rawpy

    requeridas = ("DNGLOSSYCODEC", "DNGDEFLATECODEC", "LCMS", "REDCINECODEC")
    if not all(rawpy.flags.get(nombre) for nombre in requeridas):
        raise RuntimeError(f"La compilación de LibRaw perdió funciones: {rawpy.flags}")
    informe = auditar(Path(rawpy.__file__).resolve().parent, sistema="darwin")
    informe.update(fuentes=FUENTES, funciones=rawpy.flags)
    (avisos / "COMPILACION.json").write_text(json.dumps(informe, indent=2), encoding="utf-8")
    informes = raiz / "results/publicacion"
    informes.mkdir(parents=True, exist_ok=True)
    shutil.copy2(avisos / "COMPILACION.json", informes / "rawpy_macos.json")
