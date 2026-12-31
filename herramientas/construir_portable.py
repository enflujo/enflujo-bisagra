"""Construye la aplicación autónoma en el sistema y arquitectura de destino."""

import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile
import tomllib
import zipfile
from importlib import metadata
from pathlib import Path

from .auditar_binarios import auditar
from .construir_ffmpeg import construir as construir_ffmpeg


def main():
    if sys.platform not in ("win32", "darwin", "linux"):
        raise SystemExit("Construye en Windows, macOS o Linux.")
    mac = sys.platform == "darwin"
    linux = sys.platform == "linux"
    raiz = Path(__file__).resolve().parents[1]
    os.chdir(raiz)
    version = tomllib.loads((raiz / "pyproject.toml").read_text(encoding="utf-8"))["project"][
        "version"
    ]
    trabajo = raiz / "results/empaquetado"
    trabajo.mkdir(parents=True, exist_ok=True)
    video = construir_ffmpeg()
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PIL import Image
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QGuiApplication, QImage, QPainter
    from PySide6.QtSvg import QSvgRenderer

    # Mantener la aplicación viva mientras se renderiza el icono SVG.
    _aplicacion = QGuiApplication.instance() or QGuiApplication([])
    imagen = QImage(256, 256, QImage.Format_ARGB32)
    imagen.fill(Qt.transparent)
    pintor = QPainter(imagen)
    QSvgRenderer(str(raiz / "bisagra_escritorio/recursos/enflujo.svg")).render(pintor)
    pintor.end()
    imagen.save(str(trabajo / "icono.png"))
    icono = trabajo / ("icono.icns" if mac else "icono.ico")
    if mac:
        Image.open(trabajo / "icono.png").save(icono)
    elif not linux:
        Image.open(trabajo / "icono.png").save(
            icono, sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
        )
    else:
        icono = trabajo / "icono.png"
    # Los fuentes físicos también se incluyen: las firmas del motor los necesitan.
    datos = []
    for paquete in ("bisagra", "bisagra_escritorio"):
        for archivo in (raiz / paquete).rglob("*"):
            if (
                archivo.is_file()
                and archivo.suffix in (".py", ".lua", ".svg", ".json")
                and "__pycache__" not in archivo.parts
            ):
                datos.append((str(archivo), archivo.parent.relative_to(raiz).as_posix()))
    import PyInstaller.__main__

    argumentos = [
        str(raiz / "herramientas/entrada_portable.py"),
        "--name",
        "bisagra",
        "--onedir",
        "--windowed",
        "--noupx",
        "--icon",
        str(icono),
        "--noconfirm",
        "--distpath",
        str(trabajo / "aplicacion"),
        "--workpath",
        str(trabajo / "construccion"),
        "--specpath",
        str(trabajo),
        "--paths",
        str(raiz),
        "--hidden-import",
        "PySide6.QtSvg",
        "--exclude-module",
        "matplotlib",
        "--exclude-module",
        "PySide6.QtWebEngineCore",
        "--exclude-module",
        "PySide6.QtWebEngineWidgets",
        "--exclude-module",
        "PySide6.QtPdf",
        "--exclude-module",
        "PySide6.QtPdfWidgets",
        "--exclude-module",
        "tkinter",
    ]
    if mac:
        argumentos.extend(
            ["--osx-bundle-identifier", "org.enflujo.bisagra", "--codesign-identity", "-"]
        )
    for origen, destino in datos:
        argumentos.extend(["--add-data", origen + os.pathsep + destino])
    for archivo in sorted(video.rglob("*")):
        if archivo.is_file():
            destino_video = "video/" + archivo.parent.relative_to(video).as_posix()
            argumentos.extend(
                [
                    "--add-binary" if archivo.parent.name == "bin" else "--add-data",
                    str(archivo) + os.pathsep + destino_video,
                ]
            )
    PyInstaller.__main__.run(argumentos)
    bundle = trabajo / "aplicacion/bisagra.app"
    aplicacion = bundle / "Contents/Resources" if mac else trabajo / "aplicacion/bisagra"
    for nombre in ("LICENSE", "THIRD_PARTY_NOTICES.md"):
        shutil.copyfile(raiz / nombre, aplicacion / nombre)
    (aplicacion / "LEEME.txt").write_text(
        f"bisagra {version}\n\n"
        + (
            "Abre el DMG y arrastra bisagra a Aplicaciones. Luego abre bisagra desde Aplicaciones.\n"
            "No necesitas instalar Python. Esta entrega no tiene notarización de Apple.\n\n"
            if mac
            else "Extrae todo el archivo tar.gz y abre bisagra, o instala el Flatpak.\n"
            "El tar.gz requiere glibc 2.39 o posterior; usa Flatpak para el entorno incluido.\n\n"
            if linux
            else "Descomprime todo el ZIP en una carpeta y abre bisagra.exe.\n"
            "No necesitas instalar Python ni usar la terminal. Mantén la carpeta _internal junto al ejecutable.\n\n"
        )
        + "Los trabajos y proyectos se guardan de forma predeterminada en Documentos/bisagra.\n"
        "FFmpeg y ffprobe vienen incluidos: puedes preparar vistas y exportar video sin descargas adicionales.\n"
        "El sistema puede mostrar un aviso de editor no verificado.\n"
        "Comprueba el origen de la descarga. No necesitas desactivar el antivirus ni ejecutar como administrador.\n\n"
        "Licencias y orígenes de bibliotecas: carpeta licencias. El código de la aplicación se distribuye por separado en el ZIP de fuentes.\n",
        encoding="utf-8",
    )
    licencias = aplicacion / "licencias"
    licencias.mkdir(exist_ok=True)
    if mac and platform.machine() == "x86_64":
        shutil.copytree(raiz / "results/rawpy-macos/avisos", licencias / "rawpy-macos")
    origenes = []
    for nombre in (
        "numpy",
        "opencv-python-headless",
        "rawpy",
        "tifffile",
        "pillow",
        "PySide6",
        "PySide6_Essentials",
        "PySide6_Addons",
        "shiboken6",
    ):
        distribucion = metadata.distribution(nombre)
        copiados = []
        for archivo in distribucion.files or []:
            relativa = Path(str(archivo))
            if ".." in relativa.parts or relativa.is_absolute():
                continue
            if not any(
                x in relativa.as_posix().lower()
                for x in ("license", "licence", "copying", "copyright", "notice")
            ):
                continue
            original = distribucion.locate_file(archivo)
            if not original.is_file() or original.suffix.lower() in (
                ".dll",
                ".pyd",
                ".lib",
                ".exe",
                ".pyc",
            ):
                continue
            destino = licencias / nombre / relativa
            destino.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(original, destino)
            copiados.append(relativa.as_posix())
        origenes.append(
            {
                "paquete": nombre,
                "version": distribucion.version,
                "origen": f"https://pypi.org/project/{nombre}/{distribucion.version}/",
                "fuentes": distribucion.metadata.get_all("Project-URL") or [],
                "avisos": copiados,
            }
        )
    for candidato in (Path(sys.base_prefix) / "LICENSE.txt", Path(sys.base_prefix) / "LICENSE"):
        if candidato.is_file():
            shutil.copyfile(candidato, licencias / "Python-LICENSE.txt")
            break
    (licencias / "ORIGENES.json").write_text(
        json.dumps(origenes, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (licencias / "LEEME.txt").write_text(
        "Las bibliotecas conservan sus licencias; no se relicencian como MIT.\n"
        "Consulta los avisos incluidos y ORIGENES.json para versiones, proveedores y enlaces a fuentes.\n"
        "Las bibliotecas compartidas se encuentran en _internal (Windows/Linux) o Contents/Frameworks (macOS) y se pueden sustituir por compilaciones compatibles.\n"
        "Qt: https://download.qt.io/official_releases/QtForPython/ y https://download.qt.io/official_releases/qt/\n"
        "LibRaw: https://github.com/LibRaw/LibRaw ; rawpy: https://github.com/letmaik/rawpy\n"
        "Python: https://www.python.org/downloads/source/\n"
        "PyInstaller: https://pyinstaller.org/en/stable/license.html (incluye excepción para ejecutables generados).\n"
        "FFmpeg y ffprobe: versión, receta, fuentes y licencias en video/ dentro de _internal (Windows/Linux) o Contents/Resources (macOS).\n"
        "Las bibliotecas multimedia de Qt conservan los avisos de su distribución.\n",
        encoding="utf-8",
    )
    informe = auditar(bundle if mac else aplicacion)
    ruta_informe = raiz / "results/publicacion/binarios.json"
    ruta_informe.parent.mkdir(parents=True, exist_ok=True)
    ruta_informe.write_text(json.dumps(informe, indent=2), encoding="utf-8")
    (aplicacion / "COMPATIBILIDAD.json").write_text(
        json.dumps(
            {
                "objetivo_macos": "12.0" if mac else None,
                "glibc_maxima": "2.39" if linux else None,
                "sistema": sys.platform,
                "arquitectura": platform.machine(),
                "python": sys.version,
                "prueba_hardware": False,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    if mac:
        import plistlib

        plist = bundle / "Contents/Info.plist"
        informacion = plistlib.loads(plist.read_bytes())
        informacion.update(
            CFBundleShortVersionString=version,
            CFBundleVersion=version,
            NSHighResolutionCapable=True,
            LSMinimumSystemVersion="12.0",
        )
        plist.write_bytes(plistlib.dumps(informacion))
        # Los avisos y metadatos se agregan después de PyInstaller: volver a firmar el bundle.
        subprocess.run(["codesign", "--force", "--deep", "--sign", "-", str(bundle)], check=True)
        subprocess.run(["codesign", "--verify", "--deep", "--strict", str(bundle)], check=True)
        arquitectura = platform.machine()
        if arquitectura not in ("arm64", "x86_64"):
            raise SystemExit(f"Arquitectura no admitida: {arquitectura}")
        destino = raiz / "dist" / f"bisagra-{version}-macos-{arquitectura}.dmg"
        destino.parent.mkdir(exist_ok=True)
        # ditto conserva los enlaces y permisos del bundle; zipfile no lo haría.
        with tempfile.TemporaryDirectory(prefix="bisagra-dmg-") as temporal:
            contenido = Path(temporal)
            subprocess.run(["ditto", str(bundle), str(contenido / "bisagra.app")], check=True)
            (contenido / "Applications").symlink_to("/Applications", target_is_directory=True)
            (contenido / "LEEME.txt").write_text(
                (aplicacion / "LEEME.txt").read_text(encoding="utf-8"), encoding="utf-8"
            )
            subprocess.run(
                [
                    "hdiutil",
                    "create",
                    "-volname",
                    "bisagra",
                    "-srcfolder",
                    str(contenido),
                    "-ov",
                    "-format",
                    "UDZO",
                    str(destino),
                ],
                check=True,
            )
    elif linux:
        arquitectura = {"aarch64": "arm64", "x86_64": "x86_64"}.get(platform.machine())
        if arquitectura is None:
            raise SystemExit("Linux requiere x86_64 o ARM64.")
        destino = raiz / "dist" / f"bisagra-{version}-linux-{arquitectura}.tar.gz"
        destino.parent.mkdir(exist_ok=True)
        # tar conserva permisos y enlaces de bibliotecas de PyInstaller.
        with tarfile.open(destino, "w:gz") as paquete:
            paquete.add(aplicacion, arcname="bisagra")
    else:
        destino = raiz / "dist" / f"bisagra-{version}-windows-x64.zip"
        destino.parent.mkdir(exist_ok=True)
        with zipfile.ZipFile(destino, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as paquete:
            for archivo in sorted(aplicacion.rglob("*")):
                if archivo.is_file():
                    paquete.write(archivo, Path("bisagra") / archivo.relative_to(aplicacion))
    huella = hashlib.sha256(destino.read_bytes()).hexdigest()
    (destino.parent / (destino.name + ".sha256")).write_text(
        f"{huella}  {destino.name}\n", encoding="ascii"
    )
    print(f"Paquete: {destino.name} ({destino.stat().st_size:,} bytes)")


if __name__ == "__main__":
    main()
