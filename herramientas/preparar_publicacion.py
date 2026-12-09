"""Revisa la selección pública y crea un ZIP fuente sin archivos de trabajo."""

import ast
import hashlib
import json
import re
import tomllib
import zipfile
from pathlib import Path

CARPETAS = (
    "bisagra",
    "bisagra_escritorio",
    "tests",
    "herramientas",
    "experimentos",
    "ejemplos",
    "docs",
    ".github",
)
ARCHIVOS = (
    "README.md",
    "LICENSE",
    "CONTRIBUTING.md",
    "CHANGELOG.md",
    "THIRD_PARTY_NOTICES.md",
    "AGENTS.md",
    "pyproject.toml",
    "MANIFEST.in",
    ".gitignore",
    ".gitattributes",
    "requirements-desktop.txt",
    "requirements-lock.txt",
    "Abrir bisagra.vbs",
)
EXTENSIONES = {
    ".py",
    ".json",
    ".lua",
    ".svg",
    ".md",
    ".yml",
    ".yaml",
    ".toml",
    ".in",
    ".txt",
    ".vbs",
}
EXCLUIDAS = {"__pycache__", ".mpl-cache", ".pytest_cache", ".ruff_cache"}


def seleccion_publica(raiz):
    archivos = [raiz / nombre for nombre in ARCHIVOS]
    for carpeta in CARPETAS:
        archivos.extend(
            p
            for p in (raiz / carpeta).rglob("*")
            if p.is_file() and not any(parte in EXCLUIDAS for parte in p.relative_to(raiz).parts)
        )
    return sorted(set(archivos))


def revisar(raiz, archivos):
    errores = []
    secretos = [
        re.compile(r"gh[pousr]_[A-Za-z0-9]{30,}"),
        re.compile(r"sk-proj-[A-Za-z0-9_-]{30,}"),
        re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
    ]
    for archivo in archivos:
        relativa = archivo.relative_to(raiz)
        if archivo.is_symlink() or archivo.is_junction() or archivo.resolve() != archivo:
            errores.append(f"{relativa}: enlace no permitido")
            continue
        if not archivo.is_file():
            errores.append(f"{relativa}: falta un archivo requerido")
            continue
        if archivo.name not in ARCHIVOS and archivo.suffix not in EXTENSIONES:
            errores.append(f"{relativa}: tipo de archivo no previsto")
            continue
        if archivo.stat().st_size > 2 * 1024 * 1024:
            errores.append(f"{relativa}: tamaño inesperado")
            continue
        try:
            texto = archivo.read_text(encoding="utf-8-sig")
        except UnicodeError:
            errores.append(f"{relativa}: archivo binario no previsto")
            continue
        if any(patron.search(texto) for patron in secretos):
            errores.append(f"{relativa}: posible credencial; revisar antes de publicar")
        if archivo.suffix == ".py":
            try:
                ast.parse(texto, filename=str(relativa))
            except SyntaxError as error:
                errores.append(f"{relativa}: {error.msg}")
        if archivo.suffix == ".json":
            try:
                json.loads(texto)
            except ValueError:
                errores.append(f"{relativa}: JSON inválido")
        if archivo.suffix == ".md":
            for enlace in re.findall(r"\]\(([^)]+)\)", texto):
                destino = enlace.split("#", 1)[0]
                if not destino or re.match(r"\w+://|mailto:", destino):
                    continue
                if not (archivo.parent / destino).exists():
                    errores.append(f"{relativa}: enlace local roto: {destino}")
    return errores


def main():
    raiz = Path(__file__).resolve().parents[1]
    archivos = seleccion_publica(raiz)
    errores = revisar(raiz, archivos)
    if errores:
        raise SystemExit("\n".join(errores))
    version = tomllib.loads((raiz / "pyproject.toml").read_text(encoding="utf-8"))["project"][
        "version"
    ]
    nombre = f"bisagra-{version}"
    destino = raiz / "dist"
    destino.mkdir(exist_ok=True)
    manifiesto = [
        {
            "archivo": p.relative_to(raiz).as_posix(),
            "bytes": p.stat().st_size,
            "sha256": hashlib.sha256(p.read_bytes()).hexdigest(),
        }
        for p in archivos
    ]
    zip_ruta = destino / f"{nombre}-fuentes.zip"
    with zipfile.ZipFile(zip_ruta, "w", zipfile.ZIP_DEFLATED) as archivo_zip:
        for archivo in archivos:
            archivo_zip.write(archivo, f"{nombre}/{archivo.relative_to(raiz).as_posix()}")
    informe = raiz / "results" / "publicacion"
    informe.mkdir(parents=True, exist_ok=True)
    (informe / "inventario_publico.json").write_text(
        json.dumps({"version": version, "archivos": manifiesto}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"{len(archivos)} archivos revisados. ZIP: {zip_ruta.name}")


if __name__ == "__main__":
    main()
