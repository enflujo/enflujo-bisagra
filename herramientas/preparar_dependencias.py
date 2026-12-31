"""Instala ruedas para el mínimo de macOS, incluso desde un Mac más reciente."""

import os
import platform
import subprocess
import sys
from pathlib import Path


def main():
    raiz = Path(__file__).resolve().parents[1]
    if sys.platform == "darwin":
        os.environ["MACOSX_DEPLOYMENT_TARGET"] = "12.0"
        opciones = (
            "-DCMAKE_OSX_DEPLOYMENT_TARGET=12.0 -DWITH_FFMPEG=OFF "
            "-DWITH_AVIF=OFF "
            "-DWITH_AVFOUNDATION=OFF -DWITH_OPENCL=OFF -DWITH_IPP=OFF "
            "-DBUILD_TESTS=OFF -DBUILD_PERF_TESTS=OFF -DBUILD_opencv_apps=OFF "
            "-DBUILD_opencv_python3=ON "
            "-DBUILD_LIST=core,imgproc,imgcodecs,video,geometry,flann,photo,features,calib,python3"
        )
        # AVIF no es una entrada de bisagra. Su detección automática incorpora
        # libavif/libaom de Homebrew, que pueden exigir macOS 14 aunque OpenCV
        # se compile para 12. El mínimo no se propaga a bibliotecas ya compiladas.
        # El generador de tipos de OpenCV 5 refina incondicionalmente Feature2D
        # y las funciones de calibración: omitir estos módulos impide generar
        # py.typed y, aunque el binario compile, la rueda queda incompleta.
        os.environ["CMAKE_ARGS"] = opciones
        os.environ["CMAKE_BUILD_PARALLEL_LEVEL"] = "3"
        arquitectura = platform.machine()
        if arquitectura not in ("arm64", "x86_64"):
            raise SystemExit("La construcción requiere Mac de 64 bits.")
        ruedas = raiz / "results/ruedas-macos" / arquitectura
        ruedas.mkdir(parents=True, exist_ok=True)
        # pip ejecutado en macOS 15 elegiría, por ejemplo, NumPy para macOS 14.
        # Descargar para 12 obliga a seleccionar la variante compatible.
        requisitos = [
            linea
            for linea in (raiz / "requirements-lock.txt").read_text(encoding="utf-8").splitlines()
            if linea
            and not linea.startswith("#")
            and not linea.startswith("opencv-python-headless==")
            and not (arquitectura == "x86_64" and linea.startswith("rawpy=="))
        ]
        subprocess.run(
            [
                sys.executable,
                "-m",
                "pip",
                "download",
                "--only-binary=:all:",
                "--platform",
                f"macosx_12_0_{arquitectura}",
                "--python-version",
                "3.13",
                "--implementation",
                "cp",
                "--abi",
                "cp313",
                "--dest",
                str(ruedas),
                *requisitos,
            ],
            check=True,
        )
        subprocess.run(
            [
                sys.executable,
                "-m",
                "pip",
                "install",
                "--no-index",
                "--find-links",
                str(ruedas),
                *requisitos,
            ],
            check=True,
        )
        if arquitectura == "x86_64":
            # rawpy no publica rueda Intel para esta versión; compilar LibRaw incluido.
            subprocess.run(
                [sys.executable, "-m", "pip", "install", "--no-binary=rawpy", "rawpy==0.28.0"],
                check=True,
            )
        # El motor requiere findTransformECCWithMask de OpenCV 5. Sus ruedas
        # oficiales exigen macOS posterior a Monterey: compilar la misma versión.
        subprocess.run(
            [
                sys.executable,
                "-m",
                "pip",
                "install",
                "--no-binary=opencv-python-headless",
                "--no-cache-dir",
                "--build-constraint",
                str(raiz / "herramientas/requisitos-compilacion-macos.txt"),
                "opencv-python-headless==5.0.0.93",
            ],
            check=True,
        )
    subprocess.run(
        [sys.executable, "-m", "pip", "install", ".[escritorio,desarrollo,empaquetado]"],
        cwd=raiz,
        check=True,
    )


if __name__ == "__main__":
    main()
