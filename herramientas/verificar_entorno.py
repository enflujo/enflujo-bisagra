"""Comprueba las bibliotecas nativas de escritorio antes de compilar o probar."""

import os


def main():
    """Carga todos los módulos Qt utilizados y crea una aplicación sin pantalla."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import qVersion
    from PySide6.QtMultimedia import QMediaPlayer
    from PySide6.QtMultimediaWidgets import QVideoWidget
    from PySide6.QtSvg import QSvgRenderer
    from PySide6.QtWidgets import QApplication

    aplicacion = QApplication.instance() or QApplication(["bisagra-verificar-entorno"])
    reproductor = QMediaPlayer()
    visor = QVideoWidget()
    reproductor.setVideoOutput(visor)
    _svg = QSvgRenderer()
    print(f"Qt {qVersion()}: interfaz, SVG y multimedia cargados correctamente.")
    reproductor.setVideoOutput(None)
    visor.close()
    # Retener los objetos Qt hasta después de procesar los eventos de limpieza.
    aplicacion.processEvents()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
