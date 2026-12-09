"""Comprueba el paquete instalado al ejecutarse desde fuera de las fuentes."""

import importlib.metadata
import json
import os
import tempfile
import time
from importlib.resources import files
from pathlib import Path


def main():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QSettings, QTimer
    from PySide6.QtWidgets import QApplication

    import bisagra
    from bisagra_escritorio import preferencias
    from bisagra_escritorio.aplicacion import Ventana
    from bisagra_escritorio.interfaz import aplicar_estilo

    version = importlib.metadata.version("bisagra")
    paquete = Path(bisagra.__file__).resolve()
    if "site-packages" not in paquete.parts:
        raise RuntimeError("Se importaron las fuentes locales, no el paquete instalado.")
    recursos = files("bisagra_escritorio")
    for nombre in (
        "recursos/enflujo.svg",
        "importar_fusion.lua",
        "importar_planar_completo.lua",
        "lanzador_fusion.lua",
        "optimizar_fusion.lua",
    ):
        if not recursos.joinpath(nombre).is_file():
            raise RuntimeError("Falta el recurso " + nombre)
    with tempfile.TemporaryDirectory() as temporal:
        preferencias.ajustes = lambda: QSettings(
            str(Path(temporal) / "preferencias.ini"), QSettings.IniFormat
        )
        app = QApplication([])
        aplicar_estilo(app)
        ventana = Ventana()
        ventana.show()
        reloj = QTimer()
        limite = time.monotonic() + 45
        agotado = [False]

        def terminar():
            if ventana.trabajador and ventana.trabajador.isRunning():
                if time.monotonic() > limite:
                    agotado[0] = True
                    ventana.trabajador.cancelacion.set()
                return
            if ventana.close():
                reloj.stop()
                app.quit()

        reloj.timeout.connect(terminar)
        reloj.start(50)
        app.exec()
        if agotado[0]:
            raise RuntimeError("La inicialización superó el tiempo de comprobación.")
    print(
        json.dumps(
            {
                "version": version,
                "paquete_instalado": True,
                "recursos": True,
                "interfaz_abierta_y_cerrada": True,
            }
        )
    )


if __name__ == "__main__":
    main()
