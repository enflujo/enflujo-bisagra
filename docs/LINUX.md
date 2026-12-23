# bisagra para Linux y Raspberry Pi

Las entregas Linux son experimentales hasta reunir pruebas en computadores
reales. Se construyen para x86_64 (Intel/AMD) y ARM64 (incluye Raspberry Pi
con sistema de 64 bits). Consulta [COMPATIBILIDAD.md](COMPATIBILIDAD.md).

## Instalar Flatpak

Prepara Flatpak según la [guía de tu distribución](https://flatpak.org/setup/).
Descarga de Releases el archivo `linux-x86_64.flatpak` o `linux-arm64.flatpak`.
Ábrelo con el instalador de software del escritorio. También se puede instalar
desde la carpeta de descargas, sustituyendo VERSION por la versión descargada:

```sh
flatpak install --user ./bisagra-VERSION-linux-arm64.flatpak
flatpak run org.enflujo.bisagra
```

La primera instalación puede descargar el runtime Freedesktop 25.08. Python,
Qt, el motor, FFmpeg y ffprobe vienen en la aplicación. El paquete permite
acceso a la carpeta personal y a discos montados en `/media`, `/mnt` y
`/run/media`. Otros puntos de montaje necesitan permisos adicionales de Flatpak.

Para actualizar, guarda el proyecto, cierra bisagra e instala el nuevo archivo
`.flatpak`. Las entregas sueltas de GitHub no configuran un repositorio de
actualizaciones automáticas de Flatpak. La opción de actualización en bisagra
abre la descarga; no intenta reemplazar la instalación desde el sandbox.

## Alternativa portátil

Los archivos `linux-*.tar.gz` conservan permisos y enlaces. Extráelos completos
y ejecuta `bisagra/bisagra`; conserva `_internal` junto al ejecutable. Requieren
glibc 2.39 o posterior y bibliotecas gráficas del sistema, por lo que Flatpak
es la primera opción para usuarios de otras distribuciones. No se pueden usar
en Alpine/musl ni en un sistema de otra arquitectura.

## Construcción nativa

Con Python 3.13 y compilador C/C++, make, pkg-config, binutils y Flatpak:

En Ubuntu 24.04 instala las bibliotecas gráficas y de audio desde la misma
lista que utilizan ambos workflows. Qt Multimedia requiere `libpulse0` para
cargar y el escritorio X11 necesita, entre otras, `libxcb-shape0`:

```sh
sudo apt-get update
xargs -a herramientas/requisitos-sistema-linux.txt sudo apt-get install -y
```

```sh
python3.13 -m venv .venv
.venv/bin/python -B -m herramientas.preparar_dependencias
.venv/bin/python -B -m herramientas.verificar_entorno
.venv/bin/python -B -m herramientas.probar
.venv/bin/python -B -m herramientas.construir_ffmpeg
.venv/bin/python -B -m herramientas.construir_portable
.venv/bin/python -B -m herramientas.verificar_portable
flatpak remote-add --user --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo
flatpak install --user flathub org.freedesktop.Platform//25.08 org.freedesktop.Sdk//25.08
.venv/bin/python -B -m herramientas.construir_flatpak
```

En x86_64 se necesita NASM; en ARM64 no. El constructor de Flatpak instala y
ejecuta la entrega de prueba bajo `org.enflujo.bisagra`, rama `prueba`, para
verificarla. Construye en un entorno de desarrollo, no sobre una instalación
que esté en uso. El workflow nativo usa Ubuntu 24.04 en ambas arquitecturas.

Los errores de inicio se escriben en `$XDG_STATE_HOME/bisagra/error_inicio.log`
o `~/.local/state/bisagra/error_inicio.log`; Flatpak puede redirigir la carpeta
de estado dentro de su espacio de datos.
