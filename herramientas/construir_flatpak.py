"""Envuelve y verifica el ejecutable Linux en un runtime Flatpak mantenido."""

import hashlib
import json
import platform
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

ID = "org.enflujo.bisagra"
RUNTIME = "25.08"


def ejecutar(*args, **opciones):
    """Ejecuta Flatpak sin ocultar fallos de construcción o de aislamiento."""
    return subprocess.run(["flatpak", *map(str, args)], check=True, **opciones)


def main():
    if sys.platform != "linux":
        raise SystemExit("Construye Flatpak en Linux de la arquitectura destino.")
    raiz = Path(__file__).resolve().parents[1]
    version = tomllib.loads((raiz / "pyproject.toml").read_text(encoding="utf-8"))["project"][
        "version"
    ]
    arquitectura = {"aarch64": "arm64", "x86_64": "x86_64"}[platform.machine()]
    trabajo = raiz / "results/flatpak"
    trabajo.mkdir(parents=True, exist_ok=True)
    # Directorios únicos: un reintento nunca mezcla un paquete con una exportación anterior.
    with tempfile.TemporaryDirectory(dir=trabajo) as temporal:
        arbol = Path(temporal) / "aplicacion"
        repo = Path(temporal) / "repo"
        ejecutar(
            "build-init", arbol, ID, "org.freedesktop.Sdk", "org.freedesktop.Platform", RUNTIME
        )
        archivos = arbol / "files"
        destino = archivos / "lib/bisagra"
        shutil.copytree(raiz / "results/empaquetado/aplicacion/bisagra", destino, symlinks=True)
        lanzador = archivos / "bin/bisagra"
        lanzador.parent.mkdir(parents=True, exist_ok=True)
        lanzador.write_text('#!/bin/sh\nexec /app/lib/bisagra/bisagra "$@"\n', encoding="utf-8")
        lanzador.chmod(0o755)
        escritorio = archivos / "share/applications" / (ID + ".desktop")
        escritorio.parent.mkdir(parents=True, exist_ok=True)
        escritorio.write_text(
            f"[Desktop Entry]\nType=Application\nName=bisagra\nExec=bisagra\nIcon={ID}\n"
            "Categories=AudioVideo;Video;\nTerminal=false\nComment=Estabilización de película digitalizada\n",
            encoding="utf-8",
        )
        icono = archivos / "share/icons/hicolor/256x256/apps" / (ID + ".png")
        icono.parent.mkdir(parents=True, exist_ok=True)
        # Reutilizar el icono renderizado evita depender de un cargador SVG
        # en el equipo que valida y exporta el Flatpak.
        shutil.copyfile(raiz / "results/empaquetado/icono.png", icono)
        ejecutar(
            "build-finish",
            "--command=bisagra",
            "--share=ipc",
            "--share=network",
            "--socket=wayland",
            "--socket=fallback-x11",
            "--device=dri",
            "--filesystem=home",
            "--filesystem=/media",
            "--filesystem=/mnt",
            "--filesystem=/run/media",
            arbol,
        )
        ejecutar("build-export", repo, arbol, "prueba")
        paquete = raiz / "dist" / f"bisagra-{version}-linux-{arquitectura}.flatpak"
        ejecutar(
            "build-bundle",
            repo,
            paquete,
            ID,
            "prueba",
            "--runtime-repo=https://dl.flathub.org/repo/flathub.flatpakrepo",
        )
        ejecutar("install", "--user", "--noninteractive", "--reinstall", paquete)
        informe = raiz / "results/publicacion/flatpak_verificado.json"
        informe.unlink(missing_ok=True)
        ejecutar(
            "run",
            "--env=QT_QPA_PLATFORM=offscreen",
            f"--filesystem={informe.parent}",
            ID,
            "--verificar-paquete",
            informe,
            timeout=300,
        )
        from .verificar_portable import comprobar_resultado

        comprobar_resultado(json.loads(informe.read_text(encoding="utf-8")))
        datos = subprocess.check_output(
            ["flatpak", "info", "--user", "--show-runtime", ID], text=True
        ).strip()
        (raiz / "results/publicacion/flatpak_runtime.json").write_text(
            json.dumps({"runtime": datos, "rama": "prueba", "arquitectura": arquitectura}),
            encoding="utf-8",
        )
        with paquete.open("rb") as entrada:
            huella = hashlib.file_digest(entrada, "sha256").hexdigest()
        paquete.with_name(paquete.name + ".sha256").write_text(
            f"{huella}  {paquete.name}\n",
            encoding="ascii",
        )


if __name__ == "__main__":
    main()
