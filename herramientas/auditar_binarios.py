"""Comprueba arquitectura y mínimos del sistema de los binarios distribuidos."""

import argparse
import json
import platform
import re
import struct
import subprocess
import sys
import zipfile
from pathlib import Path

MACOS_MINIMO = (12, 0, 0)
GLIBC_MAXIMA = (2, 39)
ARQUITECTURAS_MAC = {0x01000007: "x86_64", 0x0100000C: "arm64"}


def versiones_macho(datos):
    """Lee las versiones y dependencias Mach-O, también en archivos universales."""
    magic = datos[:4]
    universales = {b"\xca\xfe\xba\xbe": (">", False), b"\xca\xfe\xba\xbf": (">", True)}
    if magic in universales:
        orden, grande = universales[magic]
        cantidad = struct.unpack_from(orden + "I", datos, 4)[0]
        formato = orden + ("iiQQII" if grande else "iiIII")
        resultados = []
        for i in range(cantidad):
            registro = struct.unpack_from(formato, datos, 8 + i * struct.calcsize(formato))
            inicio, longitud = registro[2:4]
            resultados.extend(versiones_macho(datos[inicio : inicio + longitud]))
        return resultados
    if magic not in (b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe"):
        return []
    cabecera = struct.unpack_from("<IiiIIII", datos)
    arquitectura = ARQUITECTURAS_MAC.get(cabecera[1], str(cabecera[1]))
    posicion = 32 if magic == b"\xcf\xfa\xed\xfe" else 28
    versiones, dependencias = [], []
    for _ in range(cabecera[4]):
        comando, longitud = struct.unpack_from("<II", datos, posicion)
        if longitud < 8 or posicion + longitud > len(datos):
            raise ValueError("Comando Mach-O truncado.")
        if comando == 0x24:
            versiones.append(struct.unpack_from("<I", datos, posicion + 8)[0])
        if comando == 0x32:
            sistema, version = struct.unpack_from("<II", datos, posicion + 8)
            if sistema != 1:
                raise ValueError("El bundle contiene un binario para otra plataforma Apple.")
            versiones.append(version)
        if comando in (0xC, 0x80000018, 0x8000001F, 0x80000023):
            inicio = posicion + struct.unpack_from("<I", datos, posicion + 8)[0]
            dependencias.append(datos[inicio : posicion + longitud].split(b"\0")[0].decode())
        posicion += longitud
    minima = max(versiones) if versiones else None
    return [
        {
            "arquitectura": arquitectura,
            "minimo": None if minima is None else (minima >> 16, (minima >> 8) & 255, minima & 255),
            "dependencias": dependencias,
        }
    ]


def auditar(carpeta, sistema=None, arquitectura=None):
    """Rechaza bibliotecas ajenas o con mínimos superiores a los declarados."""
    sistema = sistema or sys.platform
    arquitectura = arquitectura or platform.machine().lower()
    arquitectura = {"aarch64": "arm64", "amd64": "x86_64"}.get(arquitectura, arquitectura)
    resultados = []
    for ruta in sorted(Path(carpeta).rglob("*")):
        if not ruta.is_file() or ruta.is_symlink():
            continue
        with ruta.open("rb") as entrada:
            magic = entrada.read(4)
        nombre = str(ruta.relative_to(carpeta))
        if sistema == "darwin":
            if magic not in (
                b"\xca\xfe\xba\xbe",
                b"\xca\xfe\xba\xbf",
                b"\xcf\xfa\xed\xfe",
                b"\xce\xfa\xed\xfe",
            ):
                continue
            partes = versiones_macho(ruta.read_bytes())
            partes = [p for p in partes if p["arquitectura"] == arquitectura]
            if not partes or any(p["minimo"] is None or p["minimo"] > MACOS_MINIMO for p in partes):
                raise ValueError(f"{nombre}: arquitectura o mínimo macOS incompatible: {partes}")
            for parte in partes:
                for dependencia in parte["dependencias"]:
                    if dependencia.startswith("/") and not dependencia.startswith(
                        ("/usr/lib/", "/System/Library/")
                    ):
                        raise ValueError(f"{nombre}: dependencia externa al paquete: {dependencia}")
            resultados.append({"archivo": nombre, "partes": partes})
        elif sistema == "linux" and magic == b"\x7fELF":
            with ruta.open("rb") as entrada:
                cabecera = entrada.read(20)
            maquina = struct.unpack_from("<H" if cabecera[5] == 1 else ">H", cabecera, 18)[0]
            if cabecera[4] != 2 or maquina != {"x86_64": 62, "arm64": 183}[arquitectura]:
                raise ValueError(f"{nombre}: ELF de otra arquitectura.")
            salida = subprocess.check_output(["readelf", "--version-info", str(ruta)], text=True)
            versiones = [
                tuple(map(int, v.split(".")))
                for v in re.findall(r"\bGLIBC_(\d+\.\d+(?:\.\d+)?)", salida)
            ]
            maxima = max(versiones, default=(0, 0))
            if maxima > GLIBC_MAXIMA:
                raise ValueError(f"{nombre}: necesita glibc {maxima}, superior a {GLIBC_MAXIMA}.")
            resultados.append({"archivo": nombre, "glibc": maxima, "arquitectura": arquitectura})
    if sistema in ("darwin", "linux") and not resultados:
        raise ValueError("No se encontraron binarios para verificar.")
    return {"sistema": sistema, "arquitectura": arquitectura, "binarios": resultados}


def auditar_ruedas_macos(carpeta, arquitectura):
    """Inspecciona ruedas Mac descargadas desde cualquier sistema, sin ejecutarlas."""
    resultados = []
    for rueda in sorted(Path(carpeta).glob("*.whl")):
        cantidad = 0
        with zipfile.ZipFile(rueda) as archivo:
            for nombre in archivo.namelist():
                with archivo.open(nombre) as entrada:
                    magic = entrada.read(4)
                    if magic not in (
                        b"\xca\xfe\xba\xbe",
                        b"\xca\xfe\xba\xbf",
                        b"\xcf\xfa\xed\xfe",
                        b"\xce\xfa\xed\xfe",
                    ):
                        continue
                    partes = versiones_macho(magic + entrada.read())
                partes = [p for p in partes if p["arquitectura"] == arquitectura]
                if not partes or any(
                    p["minimo"] is None or p["minimo"] > MACOS_MINIMO for p in partes
                ):
                    raise ValueError(
                        f"{rueda.name}/{nombre}: incompatible con Monterey/{arquitectura}."
                    )
                cantidad += len(partes)
        resultados.append({"rueda": rueda.name, "binarios": cantidad})
    if not resultados or not sum(p["binarios"] for p in resultados):
        raise ValueError("No hay ruedas con binarios Mac para verificar.")
    return {"arquitectura": arquitectura, "ruedas": resultados}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("carpeta", type=Path)
    parser.add_argument("--informe", type=Path, required=True)
    parser.add_argument("--ruedas-macos", choices=("arm64", "x86_64"))
    args = parser.parse_args()
    informe = (
        auditar_ruedas_macos(args.carpeta, args.ruedas_macos)
        if args.ruedas_macos
        else auditar(args.carpeta)
    )
    args.informe.parent.mkdir(parents=True, exist_ok=True)
    args.informe.write_text(json.dumps(informe, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
