"""Adjunta las tres aplicaciones verificadas y publica una Release completa."""

import argparse
import hashlib
import json
import re
import subprocess
import tomllib
from pathlib import Path

from .versionar import notas, numero


def comprobar(descargas, version):
    numero(version)
    descargas = Path(descargas)
    archivos = []
    for carpeta, sufijo in (
        ("windows", "windows-x64.zip"),
        ("apple", "macos-arm64.dmg"),
        ("intel", "macos-x86_64.dmg"),
    ):
        archivo = descargas / carpeta / f"bisagra-{version}-{sufijo}"
        huella = archivo.with_name(archivo.name + ".sha256")
        esperado = huella.read_text(encoding="ascii").split()
        if (
            len(esperado) != 2
            or esperado[1] != archivo.name
            or not re.fullmatch(r"[0-9a-f]{64}", esperado[0])
        ):
            raise ValueError(f"Huella no válida: {huella.name}")
        if hashlib.sha256(archivo.read_bytes()).hexdigest() != esperado[0]:
            raise ValueError(f"No coincide la huella de {archivo.name}")
        archivos.extend([archivo, huella])
    fuentes = descargas / "windows" / f"bisagra-{version}-fuentes.zip"
    if not fuentes.is_file():
        raise ValueError("Falta el ZIP de fuentes de la misma construcción.")
    archivos.append(fuentes)
    sumas = descargas / "SHA256SUMS.txt"
    sumas.write_text(
        "".join(
            f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}\n"
            for p in archivos
            if not p.name.endswith(".sha256")
        ),
        encoding="ascii",
    )
    return archivos + [sumas]


def publicar(raiz, descargas, repo, *, prueba=False):
    raiz = Path(raiz)
    version = tomllib.loads((raiz / "pyproject.toml").read_text(encoding="utf-8"))["project"][
        "version"
    ]
    archivos = comprobar(descargas, version)
    etiqueta = "v" + version
    contenido = notas(raiz, repo, prueba=prueba)
    ruta = Path(descargas) / "notas.md"
    ruta.write_text(contenido, encoding="utf-8")
    gh = ["gh", "release"]
    comunes = ["--repo", repo]
    consulta = subprocess.run(
        [*gh, "view", etiqueta, *comunes, "--json", "isDraft,tagName"],
        capture_output=True,
        text=True,
    )
    if consulta.returncode == 0:
        existente = json.loads(consulta.stdout)
        if not existente["isDraft"]:
            print(f"{etiqueta} ya está publicada; no se reemplazan sus archivos.")
            return
    else:
        # Si era un error de permisos o red, create también fallará: no se oculta.
        subprocess.run(
            [
                *gh,
                "create",
                etiqueta,
                *comunes,
                "--verify-tag",
                "--draft",
                "--title",
                f"Bisagra {version}" + (" — prueba" if prueba else ""),
                "--notes-file",
                str(ruta),
            ],
            check=True,
        )
    # Un fallo de carga deja un borrador recuperable, nunca una Release pública incompleta.
    subprocess.run(
        [*gh, "upload", etiqueta, *comunes, "--clobber", *[str(p) for p in archivos]], check=True
    )
    subprocess.run(
        [
            *gh,
            "edit",
            etiqueta,
            *comunes,
            "--notes-file",
            str(ruta),
            "--draft=false",
            "--prerelease=" + str(prueba).lower(),
            "--latest=" + str(not prueba).lower(),
        ],
        check=True,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True)
    parser.add_argument("--descargas", required=True)
    parser.add_argument(
        "--prueba", action="store_true", help="Publicar como Pre-release, sin Latest"
    )
    args = parser.parse_args()
    publicar(Path(__file__).resolve().parents[1], args.descargas, args.repo, prueba=args.prueba)


if __name__ == "__main__":
    main()
