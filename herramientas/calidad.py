"""Formato e inspección estática con la configuración compartida de Ruff.

Se ejecuta desde cualquier directorio con el intérprete del entorno de
desarrollo. El modo habitual solo comprueba; --corregir aplica los arreglos
seguros de Ruff y el formato antes de volver a comprobar el resultado.
"""

import argparse
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]


def ejecutar_ruff(*argumentos: str) -> int:
    """Ejecuta Ruff en la raíz del repositorio y devuelve su código de salida."""
    resultado = subprocess.run([sys.executable, "-m", "ruff", *argumentos], cwd=RAIZ)
    return resultado.returncode


def comprobar_calidad(corregir: bool = False) -> int:
    """Comprueba estilo y formato; opcionalmente aplica correcciones seguras.

    Devuelve cero si todas las comprobaciones pasan. Un error de ejecución
    detiene la corrección. Los avisos que aún queden tras --fix se vuelven
    a evaluar después del formato, que separa instrucciones encadenadas.
    """
    if corregir:
        resultado = ejecutar_ruff("check", "--fix", ".")
        if resultado not in (0, 1):
            return resultado
        resultado = ejecutar_ruff("format", ".")
        if resultado:
            return resultado

    estilo = ejecutar_ruff("check", ".")
    formato = ejecutar_ruff("format", "--check", ".")
    return estilo or formato


def main() -> int:
    """Lee --corregir y devuelve el resultado para la terminal o el flujo de CI."""
    analizador = argparse.ArgumentParser(
        description="Comprobar el estilo y el formato de bisagra.", add_help=False
    )
    analizador.add_argument("-h", "--ayuda", action="help", help="Mostrar esta ayuda y salir")
    analizador.add_argument(
        "--corregir",
        action="store_true",
        help="Aplicar formato y correcciones seguras antes de comprobar",
    )
    opciones = analizador.parse_args()
    return comprobar_calidad(opciones.corregir)


if __name__ == "__main__":
    raise SystemExit(main())
