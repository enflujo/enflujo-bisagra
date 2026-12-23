"""Entrada de la aplicación autónoma y verificación del paquete construido."""

import json
import os
import sys
import tempfile
import traceback
from pathlib import Path


def verificar(destino):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    import threading
    import time

    import cv2
    import numpy as np
    import rawpy
    from PySide6.QtCore import QSettings, QTimer
    from PySide6.QtWidgets import QApplication

    from bisagra_escritorio import estabilizacion, herramientas_video, motor, preferencias, proyecto
    from bisagra_escritorio.aplicacion import Ventana
    from bisagra_escritorio.interfaz import aplicar_estilo

    with tempfile.TemporaryDirectory() as temporal:
        raiz = Path(temporal)
        preferencias.ajustes = lambda: QSettings(
            str(raiz / "preferencias.ini"), QSettings.IniFormat
        )
        app = QApplication([])
        aplicar_estilo(app)
        herramientas_video.restaurar()
        ventana = Ventana()
        ventana.show()
        resultado = {
            "congelada": bool(getattr(sys, "frozen", False)),
            "libraw": list(rawpy.libraw_version),
        }
        from bisagra_escritorio.diagnostico import recopilar

        resultado["equipo"] = recopilar()
        limite = time.monotonic() + 45
        reloj = QTimer()

        def comprobar():
            if ventana.trabajador and ventana.trabajador.isRunning():
                if time.monotonic() > limite:
                    ventana.trabajador.cancelacion.set()
                return
            reloj.stop()
            try:
                resultado["video"] = verificar_video_incluido(raiz)
                fuente = raiz / "originales"
                fuente.mkdir()
                imagen = np.full((600, 800), 2600, np.uint16)
                cv2.rectangle(imagen, (60, 220), (140, 340), 62000, -1)
                for i in range(6):
                    cv2.imwrite(str(fuente / f"{i:05d}.png"), imagen)
                propuesta = motor.detectar(
                    fuente,
                    0,
                    6,
                    "super8",
                    1,
                    lambda *a: None,
                    threading.Event(),
                    indice_referencia=3,
                )
                control = estabilizacion.Control()
                estado = motor.ejecutar(
                    propuesta,
                    [0],
                    raiz / "trabajo",
                    1,
                    18,
                    {"ffmpeg": None, "encoder": "libx264"},
                    lambda *a: control.pausa_solicitada.set(),
                    control,
                    crear_previsualizacion=False,
                )
                guardados = {r["ordinal"] for r in estado["raw_rows"]}
                final = estabilizacion.continuar_trabajo(
                    raiz / "trabajo", 1, lambda *a: None, estabilizacion.Control()
                )
                assert final["complete"] and len(final["rows"]) == 6
                ruta_proyecto = raiz / "verificado.bisagra"
                proyecto.guardar(ruta_proyecto, {"source": str(fuente)}, raiz / "trabajo")
                assert proyecto.cargar(ruta_proyecto)["aplicacion"] == "bisagra"
                assert app.applicationName() == "bisagra" and ventana.windowTitle().startswith(
                    "bisagra"
                )
                resultado.update(
                    interfaz=True,
                    analisis=True,
                    reanudacion=True,
                    medidos=len(final["rows"]),
                    conservados=len(guardados),
                    firma_motor=estabilizacion.firma_estimacion(),
                    nombre=app.applicationName(),
                    formato_proyecto=ruta_proyecto.suffix,
                )
            except Exception:
                resultado["error"] = traceback.format_exc()
            ventana.close()
            app.quit()

        reloj.timeout.connect(comprobar)
        reloj.start(50)
        app.exec()
        Path(destino).write_text(
            json.dumps(resultado, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        return 1 if "error" in resultado else 0


def verificar_video_incluido(raiz):
    """Codifica y decodifica cada perfil CPU usando las rutas internas explícitas."""
    import subprocess
    import threading

    from bisagra_escritorio import exportacion, herramientas_video

    carpeta = herramientas_video.incluida()
    assert carpeta is not None, "No se está usando el FFmpeg distribuido."
    ffmpeg = herramientas_video.ejecutable("ffmpeg")
    ffprobe = herramientas_video.ejecutable("ffprobe")
    manifiesto = json.loads((carpeta.parent / "VERSION.json").read_text(encoding="utf-8"))
    versiones = {}
    for nombre, programa in (("ffmpeg", ffmpeg), ("ffprobe", ffprobe)):
        versiones[nombre] = (
            exportacion.ejecutar_comando([programa, "-version"], threading.Event())
            .decode()
            .splitlines()[0]
        )
        assert versiones[nombre].startswith(nombre + " version " + manifiesto["version"] + " ")
    perfiles = ["h264", "prores422hq", "prores4444"]
    comando = [
        ffmpeg,
        "-v",
        "error",
        "-nostdin",
        "-filter_threads",
        "1",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "bgr48le",
        "-s",
        "64x48",
        "-r",
        "18",
        "-i",
        "pipe:0",
    ]
    configuraciones = []
    for perfil in perfiles:
        ajustes = {
            "preset": perfil,
            "fps": "18",
            "codificacion": {"h264": {"crf": 23, "velocidad": "fast"}},
        }
        destino = raiz / (perfil + exportacion.CONFIGURACIONES_SALIDA[perfil][4])
        comando += [
            "-map",
            "0:v:0",
            "-frames:v",
            "3",
            *exportacion.argumentos_salida(ajustes),
            str(destino),
        ]
        configuraciones.append((destino, ajustes))
    subprocess.run(
        comando,
        input=bytes(range(256)) * (64 * 48 * 6 * 3 // 256),
        capture_output=True,
        check=True,
        timeout=30,
        creationflags=exportacion.OCULTO,
    )
    for destino, ajustes in configuraciones:
        exportacion.verificar_video(destino, ajustes, 64, 48, 3, ffmpeg, ffprobe, threading.Event())
    codificadores = exportacion.ejecutar_comando(
        [ffmpeg, "-hide_banner", "-encoders"], threading.Event()
    ).decode()
    if sys.platform == "win32":
        assert "h264_nvenc" in codificadores, "Falta soporte NVENC en Windows."
    # La presencia del codificador no exige una GPU NVIDIA en el equipo de pruebas.
    return dict(versiones=versiones, perfiles=perfiles, incluida=True, lote=True)


def main():
    from multiprocessing import freeze_support

    freeze_support()
    if "--diagnostico" in sys.argv:
        from bisagra_escritorio.diagnostico import guardar

        guardar(sys.argv[sys.argv.index("--diagnostico") + 1])
        return 0
    if "--aplicar-actualizacion" in sys.argv:
        from bisagra_escritorio.actualizaciones import aplicar

        aplicar(sys.argv[sys.argv.index("--aplicar-actualizacion") + 1])
        return 0
    if "--verificar-paquete" in sys.argv:
        return verificar(sys.argv[sys.argv.index("--verificar-paquete") + 1])
    from bisagra_escritorio.aplicacion import main as abrir

    abrir()
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception:
        base = (
            Path.home() / "Library/Logs"
            if sys.platform == "darwin"
            else Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
            if sys.platform == "linux"
            else Path(os.environ.get("LOCALAPPDATA") or Path.home())
        )
        carpeta = base / "bisagra"
        carpeta.mkdir(parents=True, exist_ok=True)
        informe = carpeta / "error_inicio.log"
        informe.write_text(traceback.format_exc(), encoding="utf-8")
        if "--verificar-paquete" in sys.argv:
            Path(sys.argv[sys.argv.index("--verificar-paquete") + 1]).write_text(
                json.dumps({"error": traceback.format_exc()}), encoding="utf-8"
            )
        elif sys.platform == "win32":
            import ctypes

            ctypes.windll.user32.MessageBoxW(
                None,
                f"No se pudo abrir bisagra.\nEl detalle se guardó en:\n{informe}",
                "bisagra",
                0x10,
            )
        else:
            try:
                from PySide6.QtWidgets import QApplication, QMessageBox

                app = QApplication.instance() or QApplication([])
                QMessageBox.critical(
                    None,
                    "bisagra",
                    f"No se pudo abrir bisagra.\nEl detalle se guardó en:\n{informe}",
                )
            except Exception:
                print(f"No se pudo abrir bisagra. Consulta {informe}", file=sys.stderr)
        raise SystemExit(1)
