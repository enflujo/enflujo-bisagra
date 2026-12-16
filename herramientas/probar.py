"""Pruebas sin pantalla y con preferencias aisladas del usuario."""

import faulthandler
import json
import os
import sys
import tempfile
import time
import unittest
from functools import partial
from pathlib import Path


def preparar_temporales():
    # macOS usa /var/... como alias de /private/var/... y Windows puede usar
    # nombres cortos (RUNNER~1). Comparar siempre una única ruta física.
    tempfile.tempdir = str(Path(tempfile.gettempdir()).resolve())


class ResultadoPruebas(unittest.TextTestResult):
    """Conserva también el último estado si una biblioteca nativa se cierra."""

    def __init__(self, *args, ruta_informe, **kwargs):
        super().__init__(*args, **kwargs)
        self.ruta_informe = Path(ruta_informe)
        self.terminadas = False
        self.en_curso = None

    def guardar(self):
        informe = {
            "ejecutadas": self.testsRun,
            "fallos": len(self.failures),
            "errores": len(self.errors),
            "omitidas": len(self.skipped),
            "motivos_omision": [motivo for _, motivo in self.skipped],
            "correctas": self.terminadas and self.wasSuccessful(),
            "terminadas": self.terminadas,
            "en_curso": self.en_curso,
            "python": sys.version.split()[0],
            "plataforma": sys.platform,
            "detalles": [
                {"prueba": prueba.id(), "traza": traza}
                for prueba, traza in self.failures + self.errors
            ],
        }
        self.ruta_informe.parent.mkdir(parents=True, exist_ok=True)
        temporal = self.ruta_informe.with_suffix(".tmp")
        temporal.write_text(json.dumps(informe, ensure_ascii=False, indent=2), encoding="utf-8")
        # Un lector de Windows puede bloquear brevemente el reemplazo del informe.
        # Conservar el informe anterior hasta publicar el nuevo; no ocultar un
        # bloqueo persistente ni convertirlo en una ejecución satisfactoria.
        for intento in range(20):
            try:
                temporal.replace(self.ruta_informe)
                break
            except PermissionError:
                if intento == 19:
                    raise
                time.sleep(0.05)

    def startTestRun(self):
        super().startTestRun()
        self.guardar()

    def startTest(self, test):
        super().startTest(test)
        self.en_curso = test.id()
        self.guardar()
        self.stream.flush()

    def stopTest(self, test):
        super().stopTest(test)
        self.en_curso = None
        self.guardar()

    def stopTestRun(self):
        super().stopTestRun()
        self.terminadas = True
        self.guardar()

    def addFailure(self, test, err):
        super().addFailure(test, err)
        self.stream.writeln(self.failures[-1][1])
        self.stream.flush()
        self.guardar()

    def addError(self, test, err):
        super().addError(test, err)
        self.stream.writeln(self.errors[-1][1])
        self.stream.flush()
        self.guardar()

    def addSubTest(self, test, subtest, err):
        super().addSubTest(test, subtest, err)
        if err is not None:
            self.stream.writeln(self._exc_info_to_string(err, subtest))
            self.stream.flush()
            self.guardar()


def main():
    raiz = Path(__file__).resolve().parents[1]
    os.chdir(raiz)
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    faulthandler.enable()
    preparar_temporales()
    sys.path.insert(0, str(raiz / "tests"))
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication

    from bisagra_escritorio import preferencias

    # La referencia vive hasta que termina toda la suite. No destruir y volver
    # a crear QApplication entre pruebas de ventanas y bibliotecas multimedia.
    aplicacion = QApplication.instance() or QApplication(["bisagra-pruebas"])
    aplicacion.setQuitOnLastWindowClosed(False)
    with tempfile.TemporaryDirectory() as temporal:
        preferencias.ajustes = lambda: QSettings(
            str(Path(temporal) / "preferencias.ini"), QSettings.IniFormat
        )
        cargador = unittest.defaultTestLoader
        suite = (
            cargador.loadTestsFromNames(sys.argv[1:])
            if len(sys.argv) > 1
            else cargador.discover(str(raiz / "tests"))
        )
        clase_resultado = partial(
            ResultadoPruebas, ruta_informe=raiz / "results/publicacion/pruebas.json"
        )
        resultado = unittest.TextTestRunner(verbosity=2, resultclass=clase_resultado).run(suite)
        return 0 if resultado.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
