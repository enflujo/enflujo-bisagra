"""Consulta, descarga y reemplazo de las aplicaciones publicadas de bisagra."""

import hashlib
import json
import os
import platform
import plistlib
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path
from urllib.request import Request, urlopen

from bisagra import __version__

REPOSITORIO = "https://github.com/enflujo/enflujo-bisagra"
API = "https://api.github.com/repos/enflujo/enflujo-bisagra/releases?per_page=100"
OCULTO = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0


def numero(version):
    """Acepta únicamente versiones públicas de tres números."""
    if not re.fullmatch(r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)", version):
        raise ValueError("La publicación no tiene una versión válida.")
    return tuple(map(int, version.split(".")))


def sufijo():
    """Selecciona el paquete correspondiente al proceso instalado."""
    if sys.platform == "win32" and platform.machine().lower() in ("amd64", "x86_64"):
        return "windows-x64.zip"
    if sys.platform == "darwin":
        return "macos-arm64.dmg" if platform.machine() == "arm64" else "macos-x86_64.dmg"
    if sys.platform == "linux":
        arquitectura = {"aarch64": "arm64", "x86_64": "x86_64"}.get(platform.machine())
        if arquitectura:
            return f"linux-{arquitectura}.flatpak"
    raise ValueError("No hay actualización automática para este sistema.")


def abrir_url(url):
    """Abre una petición HTTPS con identificación y límite de espera."""
    return urlopen(Request(url, headers={"User-Agent": "bisagra/" + __version__}), timeout=30)


def seleccionar(publicaciones, actual=__version__, paquete=None):
    """Busca la publicación normal más nueva con paquete completo, también en 0.x."""
    paquete = paquete or sufijo()
    candidatas = []
    for publicacion in publicaciones:
        if publicacion.get("draft") or publicacion.get("prerelease"):
            continue
        try:
            version = publicacion["tag_name"].removeprefix("v")
            valor = numero(version)
        except (KeyError, TypeError, ValueError):
            continue
        if valor <= numero(actual):
            continue
        nombre = f"bisagra-{version}-{paquete}"
        base = f"{REPOSITORIO}/releases/download/v{version}/"
        archivos = {a["name"]: a for a in publicacion.get("assets", [])}
        if not all(
            n in archivos
            and archivos[n].get("browser_download_url") == base + n
            and archivos[n].get("state") == "uploaded"
            for n in (nombre, nombre + ".sha256")
        ):
            continue
        candidatas.append(
            {
                "version": version,
                "nombre": nombre,
                "url": base + nombre,
                "cambios": f"{REPOSITORIO}/compare/v{actual}...v{version}",
            }
        )
    return max(candidatas, key=lambda p: numero(p["version"]), default=None)


def consultar():
    """Consulta publicaciones completas sin depender de la etiqueta latest."""
    with abrir_url(API) as respuesta:
        return seleccionar(json.loads(respuesta.read(4 * 1024 * 1024)))


def instalacion():
    """Localiza la aplicación autónoma y evita modificar un entorno de desarrollo."""
    if not getattr(sys, "frozen", False):
        raise ValueError(
            "La actualización interna está disponible en la aplicación descargable. "
            "Esta sesión se ejecuta desde el código fuente."
        )
    if sys.platform == "linux":
        raise ValueError(
            "En Linux instala el nuevo Flatpak desde Descargas; no se reemplaza una aplicación en uso."
        )
    ejecutable = Path(sys.executable).resolve()
    destino = ejecutable.parents[2] if sys.platform == "darwin" else ejecutable.parent
    if sys.platform == "darwin" and destino.suffix != ".app":
        raise ValueError("No se pudo identificar la aplicación instalada.")
    if sys.platform == "darwin" and str(destino).startswith("/Volumes/"):
        raise ValueError("Mueve bisagra a Aplicaciones antes de actualizarla.")
    return destino


def extraer_zip(archivo, destino):
    """Extrae únicamente el árbol de bisagra, sin enlaces ni rutas externas."""
    with zipfile.ZipFile(archivo) as paquete:
        total = 0
        for entrada in paquete.infolist():
            partes = entrada.filename.split("/")
            if (
                partes[0] != "bisagra"
                or entrada.orig_filename != entrada.filename
                or ".." in partes
                or "\\" in entrada.filename
                or any(":" in p for p in partes)
                or stat.S_ISLNK(entrada.external_attr >> 16)
            ):
                raise ValueError("El paquete contiene una ruta no permitida.")
            total += entrada.file_size
            if total > 12 * 1024**3:
                raise ValueError("El paquete descomprimido supera el tamaño permitido.")
        paquete.extractall(destino)
    nueva = destino / "bisagra"
    if not (nueva / "bisagra.exe").is_file() or not (nueva / "_internal").is_dir():
        raise ValueError("El paquete no contiene una aplicación completa.")
    return nueva


def copiar_dmg(archivo, destino, version):
    """Monta la imagen sin Finder y copia la aplicación conservando permisos y enlaces."""
    montaje = destino / "montaje"
    montaje.mkdir()
    subprocess.run(
        ["hdiutil", "attach", str(archivo), "-readonly", "-nobrowse", "-mountpoint", str(montaje)],
        check=True,
        capture_output=True,
    )
    try:
        origen = montaje / "bisagra.app"
        with (origen / "Contents/Info.plist").open("rb") as entrada:
            if plistlib.load(entrada).get("CFBundleShortVersionString") != version:
                raise ValueError("La versión de la aplicación no coincide con la publicación.")
        nueva = destino / "bisagra.app"
        subprocess.run(["ditto", str(origen), str(nueva)], check=True, capture_output=True)
        subprocess.run(
            ["codesign", "--verify", "--deep", "--strict", str(nueva)],
            check=True,
            capture_output=True,
        )
        return nueva
    finally:
        subprocess.run(["hdiutil", "detach", str(montaje)], check=True, capture_output=True)


def preparar(publicacion, progreso, cancelar):
    """Descarga y verifica antes de preparar un ayudante independiente de la instalación."""
    destino = instalacion()
    # Junto al destino: el reemplazo mediante rename queda en el mismo volumen.
    trabajo = Path(tempfile.mkdtemp(prefix=".bisagra-actualizacion-", dir=destino.parent))
    try:
        archivo = trabajo / publicacion["nombre"]
        with abrir_url(publicacion["url"] + ".sha256") as respuesta:
            firma = respuesta.read(1024).decode("ascii").split()
        if (
            len(firma) != 2
            or firma[1] != archivo.name
            or not re.fullmatch("[a-f0-9]{64}", firma[0])
        ):
            raise ValueError("La publicación no incluye una huella SHA-256 válida.")
        huella = hashlib.sha256()
        with abrir_url(publicacion["url"]) as respuesta, archivo.open("wb") as salida:
            total = int(respuesta.headers.get("Content-Length", 0))
            recibidos = 0
            while bloque := respuesta.read(1024 * 1024):
                if cancelar.is_set():
                    raise ValueError("Descarga cancelada.")
                recibidos += len(bloque)
                if recibidos > 4 * 1024**3:
                    raise ValueError("La descarga supera el tamaño permitido.")
                salida.write(bloque)
                huella.update(bloque)
                progreso(
                    round(recibidos * 100 / total) if total else 0,
                    f"Descargando: {recibidos // 1024**2} MB",
                )
        if huella.hexdigest() != firma[0]:
            raise ValueError("La descarga no coincide con su huella. Vuelve a intentarlo.")
        progreso(100, "Preparando la actualización…")
        nueva = (
            copiar_dmg(archivo, trabajo, publicacion["version"])
            if sys.platform == "darwin"
            else extraer_zip(archivo, trabajo)
        )
        if cancelar.is_set():
            raise ValueError("Actualización cancelada.")
        ayudante = trabajo / ("ayudante.app" if sys.platform == "darwin" else "ayudante")
        shutil.copytree(destino, ayudante, symlinks=True)
        if cancelar.is_set():
            raise ValueError("Actualización cancelada.")
        ejecutable = (
            ayudante / "Contents/MacOS/bisagra"
            if sys.platform == "darwin"
            else ayudante / "bisagra.exe"
        )
        return {
            "trabajo": str(trabajo),
            "nueva": str(nueva),
            "destino": str(destino),
            "ayudante": str(ejecutable),
        }
    except Exception:
        shutil.rmtree(trabajo)
        raise


def reemplazar(nueva, destino, respaldo):
    """Reemplaza el árbol completo y restaura el anterior si no se puede instalar."""
    destino.rename(respaldo)
    try:
        nueva.rename(destino)
    except Exception:
        respaldo.rename(destino)
        raise


def esperar_proceso(pid, limite=180):
    """Espera la salida real del proceso antes de mover sus bibliotecas."""
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        manejador = kernel.OpenProcess(0x100000, False, pid)
        if not manejador:
            if ctypes.get_last_error() == 87:  # El proceso ya salió.
                return
            raise OSError("No se pudo esperar al cierre de bisagra.")
        try:
            if kernel.WaitForSingleObject(manejador, limite * 1000) != 0:
                raise TimeoutError("bisagra sigue abierta; no se reemplazó la aplicación.")
        finally:
            kernel.CloseHandle(manejador)
    else:
        hasta = time.monotonic() + limite
        while time.monotonic() < hasta:
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                return
            time.sleep(0.2)
        raise TimeoutError("bisagra sigue abierta; no se reemplazó la aplicación.")


def aplicar(ruta_plan):
    """Entrada del ayudante: espera autorización y cierre, instala y vuelve a abrir."""
    plan = json.loads(Path(ruta_plan).read_text(encoding="utf-8"))
    trabajo = Path(plan["trabajo"]).resolve()
    destino = Path(plan["destino"]).resolve()
    nueva = Path(plan["nueva"]).resolve()
    if (
        trabajo.parent != destino.parent
        or nueva.parent != trabajo
        or not trabajo.name.startswith(".bisagra-actualizacion-")
    ):
        raise ValueError("Plan de actualización no válido.")
    for _ in range(600):
        if (trabajo / "instalar").exists():
            break
        time.sleep(0.1)
    else:
        return
    respaldo = trabajo / "version-anterior"
    try:
        esperar_proceso(plan["pid"])
        reemplazar(nueva, destino, respaldo)
        try:
            comando = (
                ["open", "-n", str(destino)]
                if sys.platform == "darwin"
                else [str(destino / "bisagra.exe")]
            )
            if plan.get("proyecto"):
                if sys.platform == "darwin":
                    comando += ["--args"]
                comando += ["--abrir-proyecto", plan["proyecto"]]
            subprocess.Popen(comando, cwd=destino.parent, creationflags=OCULTO)
        except Exception:
            destino.rename(nueva)
            respaldo.rename(destino)
            raise
    except Exception as error:
        from PySide6.QtWidgets import QApplication, QMessageBox

        app = QApplication.instance() or QApplication([])
        QMessageBox.critical(
            None,
            "Actualización de bisagra",
            f"No se pudo completar la actualización: {error}\n\n"
            f"Puedes volver a abrir bisagra en:\n{destino}",
        )
        del app


def lanzar(plan):
    """Inicia el ayudante, que no instala hasta recibir la confirmación de cierre."""
    plan = dict(plan, pid=os.getpid())
    ruta = Path(plan["trabajo"]) / "plan.json"
    ruta.write_text(json.dumps(plan), encoding="utf-8")
    return subprocess.Popen(
        [plan["ayudante"], "--aplicar-actualizacion", str(ruta)],
        cwd=plan["trabajo"],
        creationflags=OCULTO,
    )
