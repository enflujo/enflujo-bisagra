"""Versionado reproducible de main para la publicación automática."""

import argparse
import os
import re
import subprocess
import tomllib
from datetime import datetime, timedelta, timezone
from pathlib import Path

ARCHIVOS = ("pyproject.toml", "bisagra/__init__.py", "README.md", "CHANGELOG.md")


def numero(version):
    if not re.fullmatch(r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)", version):
        raise ValueError(f"Versión no válida: {version}")
    return tuple(map(int, version.split(".")))


def incremento(mensaje, manual="auto"):
    if manual not in ("auto", "major", "minor", "patch"):
        raise ValueError("Incremento no reconocido.")
    if manual != "auto":
        return manual
    opciones = [v for v in ("major", "minor", "patch") if f"[{v}]" in mensaje.lower()]
    if "[skip release]" in mensaje.lower():
        if opciones:
            raise ValueError("No mezcles [skip release] con un incremento de versión.")
        return None
    if len(opciones) > 1:
        raise ValueError("Usa solo uno de [major], [minor] o [patch].")
    return opciones[0] if opciones else "patch"


def siguiente(version, tipo):
    mayor, menor, correccion = numero(version)
    return ".".join(
        map(
            str,
            {
                "major": (mayor + 1, 0, 0),
                "minor": (mayor, menor + 1, 0),
                "patch": (mayor, menor, correccion + 1),
            }[tipo],
        )
    )


def git(raiz, *args):
    return subprocess.check_output(
        ["git", "-c", "safe.directory=" + Path(raiz).as_posix(), *args],
        cwd=raiz,
        text=True,
        encoding="utf-8",
    ).strip()


def escribir(ruta, texto):
    # No normalizar los bytes de los fuentes: forman parte de la firma del motor.
    datos = ruta.read_bytes()
    fin = "\r\n" if b"\r\n" in datos else "\n"
    ruta.write_bytes(texto.replace("\r\n", "\n").replace("\n", fin).encode("utf-8"))


def resumen(titulos):
    cambios = []
    for titulo in titulos:
        if titulo.startswith("chore(release):"):
            continue
        titulo = re.sub(r"\[(?:major|minor|patch|skip release)\]", "", titulo, flags=re.I).strip()
        if titulo and titulo not in cambios:
            cambios.append(titulo)
    # Los títulos se muestran como texto, sin interpretar enlaces ni HTML.
    return (
        "\n".join("- " + re.sub(r"([\\`*_{}\[\]<>])", r"\\\1", t) for t in cambios)
        or "- Actualización de mantenimiento."
    )


def actualizar(raiz, version, titulos, fecha=None):
    raiz = Path(raiz)
    numero(version)
    ruta = raiz / "pyproject.toml"
    texto = ruta.read_text(encoding="utf-8")
    anterior = tomllib.loads(texto)["project"]["version"]
    nucleo = raiz / "bisagra/__init__.py"
    codigo = nucleo.read_text(encoding="utf-8")
    patron = r"(?m)^__version__\s*=\s*['\"]" + re.escape(anterior) + r"['\"][ \t]*$"
    codigo, n = re.subn(patron, "__version__ = '" + version + "'", codigo)
    if n != 1:
        raise ValueError("La versión del motor no coincide con pyproject.toml.")
    historia = raiz / "CHANGELOG.md"
    cambios = historia.read_text(encoding="utf-8")
    if re.search(r"(?m)^## " + re.escape(version) + r"(?:\s|$)", cambios):
        raise ValueError("La versión ya está en CHANGELOG.md.")
    fecha = fecha or datetime.now(timezone(timedelta(hours=-5))).date().isoformat()
    entrada = f"## {version} — {fecha}\n\n{resumen(titulos)}\n\n"
    inicio = re.search(r"(?m)^## ", cambios)
    if not inicio:
        raise ValueError("CHANGELOG.md no tiene secciones de versiones.")
    escribir(ruta, texto.replace('version = "' + anterior + '"', 'version = "' + version + '"', 1))
    escribir(nucleo, codigo)
    readme = raiz / "README.md"
    escribir(readme, readme.read_text(encoding="utf-8").replace(anterior, version))
    escribir(historia, cambios[: inicio.start()] + entrada + cambios[inicio.start() :])


def preparar(raiz, ejecucion, manual="auto", enviar=False):
    raiz = Path(raiz)
    if not re.fullmatch(r"\d+", ejecucion):
        raise ValueError("Identificador de ejecución no válido.")
    # Reintentar una ejecución no consume otra versión ni mueve una etiqueta.
    previos = git(
        raiz,
        "log",
        "--all",
        "--format=%H",
        "--fixed-strings",
        "--grep=Bisagra-Release-Run: " + ejecucion,
    ).splitlines()
    for revision in previos:
        mensaje = git(raiz, "show", "-s", "--format=%B", revision)
        if ("Bisagra-Release-Run: " + ejecucion) not in mensaje.splitlines():
            continue
        version = tomllib.loads(git(raiz, "show", revision + ":pyproject.toml"))["project"][
            "version"
        ]
        etiqueta = "v" + version
        if git(raiz, "rev-parse", etiqueta + "^{commit}") != revision:
            raise ValueError("La etiqueta de la ejecución cambió.")
        return {"publicar": "true", "version": version, "etiqueta": etiqueta, "revision": revision}
    tipo = incremento(git(raiz, "log", "-1", "--format=%B"), manual)
    if tipo is None:
        return {"publicar": "false"}
    cabeza = git(raiz, "rev-parse", "HEAD")
    if cabeza != git(raiz, "rev-parse", "origin/main"):
        print("Hay cambios más nuevos en main; esta ejecución no publica una revisión antigua.")
        return {"publicar": "false"}
    if git(raiz, "status", "--porcelain"):
        raise ValueError("El checkout de publicación debe estar limpio.")
    etiquetas = [
        t
        for t in git(raiz, "tag", "--merged", "HEAD", "--list", "v*").splitlines()
        if re.fullmatch(r"v\d+\.\d+\.\d+", t)
    ]
    anterior = max(etiquetas, key=lambda t: numero(t[1:])) if etiquetas else None
    actual = tomllib.loads((raiz / "pyproject.toml").read_text(encoding="utf-8"))["project"][
        "version"
    ]
    base = max([actual] + [t[1:] for t in etiquetas], key=numero)
    version = siguiente(base, tipo)
    etiqueta = "v" + version
    rango = [anterior + "..HEAD"] if anterior else ["HEAD"]
    titulos = git(raiz, "log", "--reverse", "--format=%s", *rango).splitlines()
    actualizar(raiz, version, titulos)
    git(raiz, "add", "--", *ARCHIVOS)
    git(
        raiz,
        "-c",
        "user.name=github-actions[bot]",
        "-c",
        "user.email=41898282+github-actions[bot]@users.noreply.github.com",
        "commit",
        "-m",
        f"chore(release): {etiqueta} [skip release]\n\nBisagra-Release-Run: {ejecucion}",
    )
    revision = git(raiz, "rev-parse", "HEAD")
    git(raiz, "tag", etiqueta, revision)
    if enviar:
        # Fast-forward y operación atómica: nunca sobrescribir cambios de otra persona.
        git(raiz, "push", "--atomic", "origin", "HEAD:refs/heads/main", "refs/tags/" + etiqueta)
    return {"publicar": "true", "version": version, "etiqueta": etiqueta, "revision": revision}


def notas(raiz, repo, *, prueba=False):
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo):
        raise ValueError("Repositorio no válido.")
    raiz = Path(raiz)
    version = tomllib.loads((raiz / "pyproject.toml").read_text(encoding="utf-8"))["project"][
        "version"
    ]
    numero(version)
    historia = (raiz / "CHANGELOG.md").read_text(encoding="utf-8")
    seccion = re.search(r"(?ms)^## " + re.escape(version) + r"[^\n]*\n(.*?)(?=^## |\Z)", historia)
    if not seccion:
        raise ValueError("Faltan las notas de la versión.")
    base = f"https://github.com/{repo}/releases/download/v{version}/bisagra-{version}"
    estado = (
        "Versión en desarrollo inicial; puede haber cambios de comportamiento y compatibilidad."
        if numero(version)[0] == 0
        else "Nueva versión de bisagra."
    )
    if prueba:
        estado = "Pre-release para pruebas anticipadas; no es la descarga recomendada. " + estado
    return (
        f"# Bisagra {version}\n\n{estado}\n\n"
        "## Descargas\n\n| Tu equipo | Descarga | Cómo abrir |\n|---|---|---|\n"
        f"| Windows de 64 bits | [Descargar para Windows]({base}-windows-x64.zip) | Extraer todo y abrir bisagra.exe |\n"
        f"| Mac Apple Silicon · objetivo macOS 12+ | [Descargar para Mac Apple Silicon]({base}-macos-arm64.dmg) | Arrastrar bisagra a Aplicaciones |\n"
        f"| Mac Intel · objetivo macOS 12+ | [Descargar para Mac Intel]({base}-macos-x86_64.dmg) | Arrastrar bisagra a Aplicaciones |\n"
        f"| Linux Intel/AMD de 64 bits | [Flatpak x64]({base}-linux-x86_64.flatpak) | Instalar con Flatpak |\n"
        f"| Raspberry Pi / Linux ARM64 | [Flatpak ARM64]({base}-linux-arm64.flatpak) | Sistema de 64 bits y Flatpak |\n\n"
        "Los mínimos de Mac y la experiencia en Raspberry Pi están pendientes de pruebas en equipos reales. "
        "CI comprueba arquitectura, mínimos binarios y funciones con imágenes sintéticas.\n\n"
        f"Alternativas Linux portátiles (glibc 2.39+): [x64]({base}-linux-x86_64.tar.gz) · "
        f"[ARM64]({base}-linux-arm64.tar.gz).\n\n"
        "Python y las bibliotecas vienen incluidos. En Mac, consulta Acerca de este Mac para identificar el procesador. "
        "Las aplicaciones todavía no tienen certificado de editor verificado; Mac no tiene notarización.\n\n"
        "## Antes de actualizar\n\n"
        "Termina los análisis que tengas pausados o conserva la instalación anterior para continuarlos: "
        "la firma del motor cambia y la nueva versión puede exigir crear otro análisis. "
        "El formato de proyecto sigue siendo .bisagra.\n\n"
        f"## Cambios\n\n{seccion.group(1).strip()}\n\n"
        f"[Instrucciones de uso](https://github.com/{repo}/blob/v{version}/README.md) · "
        f"[Informar un problema](https://github.com/{repo}/issues/new/choose)\n\n"
        "Los archivos «Source code» y «fuentes» son para desarrollo. Las descargas para usar la aplicación están en la tabla. "
        "SHA256SUMS.txt contiene las huellas de las aplicaciones y las fuentes.\n"
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="orden", required=True)
    p = sub.add_parser("preparar")
    p.add_argument("--ejecucion", required=True)
    p.add_argument("--incremento", default="auto")
    n = sub.add_parser("notas")
    n.add_argument("--repo", required=True)
    n.add_argument("--salida", required=True)
    args = parser.parse_args()
    raiz = Path(__file__).resolve().parents[1]
    if args.orden == "notas":
        Path(args.salida).write_text(notas(raiz, args.repo), encoding="utf-8")
        return
    resultado = preparar(raiz, args.ejecucion, args.incremento, enviar=True)
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as salida:
        for clave, valor in resultado.items():
            salida.write(f"{clave}={valor}\n")
    print(resultado)


if __name__ == "__main__":
    main()
