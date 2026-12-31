# Plataformas y comprobación de compatibilidad

La base común es Python 3.13, PySide6/Qt 6.8.3 y OpenCV 5.0.0.93.
Los proyectos siguen usando `.bisagra`. No hace falta instalar Python para
usar las aplicaciones empaquetadas.

Antes de actualizar, termina los análisis pausados o conserva la instalación
anterior para continuarlos. La firma del motor incluye los archivos de código
y cambia con esta adaptación; la continuación rechaza mezclar versiones y puede
exigir crear otro análisis. El formato `.bisagra` se conserva.

## Destinos de prueba

| Descarga | Destino | Comprobación automática |
|---|---|---|
| `windows-x64.zip` | Windows x64, Intel/AMD | Suite y aplicación autónoma en Windows |
| `macos-x86_64.dmg` | Mac Intel, objetivo macOS 12+ | Suite en macOS 15, arquitectura y mínimo de cada Mach-O |
| `macos-arm64.dmg` | Mac Apple Silicon, objetivo macOS 12+ | Suite en macOS 15, arquitectura y mínimo de cada Mach-O |
| `linux-x86_64.flatpak` | Linux de 64 bits para Intel/AMD | Ubuntu 24.04 x64, sandbox Flatpak y pantalla virtual X11 |
| `linux-arm64.flatpak` | Linux ARM64, candidato para Raspberry Pi | Ubuntu 24.04 ARM64, sandbox Flatpak y pantalla virtual X11 |
| `linux-*.tar.gz` | Linux con glibc 2.39+ de la arquitectura indicada | Extracción y ejecución sin herramientas de desarrollo en PATH |

Esta tabla describe lo que el workflow ejecuta cuando termina correctamente;
no constituye un registro de pruebas realizadas. Los informes de cada ejecución
se conservan en Artifacts. Hasta recibir pruebas en equipos reales, Monterey,
Wayland y Raspberry Pi siguen siendo objetivos experimentales. «Intel antiguo»
no significa Mac anterior a Monterey ni procesadores de 32 bits. No se promete
compatibilidad con todos los procesadores x86_64 ni con todas las distribuciones.

## Cómo se evita exigir un sistema más nuevo

En Mac se descargan las ruedas para `macosx_12_0`, aunque el runner utilice
macOS 15. Esto importa para NumPy, que publica variantes con mínimos distintos.
OpenCV 5 se compila desde fuentes para macOS 12: sus ruedas oficiales exigen
versiones posteriores y el motor necesita `findTransformECCWithMask`. No se
sustituye esa función por un algoritmo antiguo. En Intel también se compila
rawpy/LibRaw, porque la versión fijada no publica rueda para Mac Intel.
FFmpeg y x264 se compilan con el mismo mínimo.

En Intel, la receta de rawpy compila también JPEG, Little CMS y JasPer como
bibliotecas estáticas para macOS 12. Un toolchain de CMake excluye Homebrew de
la búsqueda de dependencias. Se comprueba que LibRaw conserve DNG con JPEG,
DNG deflate, gestión de color y REDCINE; el informe queda en `rawpy_macos.json`.
Las fuentes verificadas por SHA-256 y sus avisos se incluyen en las licencias
de la aplicación. Apple Silicon conserva la rueda seleccionada para macOS 12.

En OpenCV se desactiva AVIF, que no forma parte de los formatos de entrada de
bisagra. Así se evita incorporar libavif/libaom detectadas en Homebrew con un
mínimo superior a Monterey. La comprobación del entorno audita OpenCV y las
bibliotecas incluidas en su paquete antes de compilar FFmpeg; guarda el informe
`opencv_macos.json` junto a los demás informes del workflow. La auditoría final
del bundle sigue comprobando todas las bibliotecas distribuidas.

Antes de crear el DMG se inspeccionan los comandos de carga de todos los Mach-O
incluidos. Se rechazan arquitecturas incorrectas, mínimos superiores a macOS 12
y dependencias absolutas fuera de las bibliotecas del sistema. El mínimo del
Info.plist también es 12.0. Esta inspección detecta incompatibilidades de
empaquetado, pero no demuestra que todas las API utilizadas funcionen en 12:
para eso sigue haciendo falta ejecutar la aplicación en Monterey.

En Linux se comprueban arquitectura ELF y versiones GLIBC requeridas, con un
máximo de 2.39 para el archivo portátil. Flatpak utiliza
`org.freedesktop.Platform//25.08` para controlar las bibliotecas de ejecución.
Cada construcción registra su runtime. Flatpak necesita descargar ese runtime
en la primera instalación: el archivo `.flatpak` no lo incluye.

## Qué se puede revisar sin los equipos del usuario

- Pruebas de geometría, detección, proyectos, cancelación y reanudación con
  imágenes sintéticas, ejecutadas con Python 3.13 y las dependencias fijadas.
- Construcción nativa en los servidores Windows, Mac Intel, Mac ARM64,
  Linux x64 y Linux ARM64 de GitHub. Un servidor ARM64 no es una Raspberry Pi.
- Ejecución de la aplicación extraída o copiada del instalador, sin Python ni
  FFmpeg de desarrollo en PATH; verificación de la firma del motor empaquetado.
- Apertura de la interfaz en modo sin pantalla y, en Linux, con Xvfb/X11.
- En Flatpak, la misma verificación dentro del sandbox, también con X11.
- Codificación, metadatos y decodificación completa de muestras H.264 y ProRes.
- Bloqueo de publicación si falta una descarga o no coincide su SHA-256.

También se pueden descargar las ruedas Mac con `pip download --only-binary=:all:`
y `--platform macosx_12_0_x86_64` o `--platform macosx_12_0_arm64`, y auditarlas
desde Windows/Linux sin ejecutarlas:

```sh
python -B -m herramientas.auditar_binarios results/ruedas-macos/x86_64 --ruedas-macos x86_64 --informe results/publicacion/ruedas_macos_intel.json
```

Esta comprobación de las ruedas no incluye OpenCV compilado, rawpy Intel,
Python ni el lanzador final: esos se comprueban al auditar el bundle construido.

No reproducen el primer arranque de una descarga en cuarentena de macOS,
los controladores gráficos del usuario, una sesión Wayland real, discos externos
con permisos particulares, las instrucciones de un Intel antiguo ni el consumo
de memoria, temperatura y velocidad de una Pi con capturas reales.

## Probar Raspberry Pi

Raspberry Pi OS es Linux. La descarga apropiada es **Linux ARM64** y requiere
un sistema de **64 bits** con escritorio para abrir la interfaz. La edición
Lite no proporciona escritorio. Pi Zero, sistemas de 32 bits y variantes ARM
distintas de ARM64 no están incluidos.

El primer equipo de referencia propuesto es Pi 5 con 8 GB, refrigeración activa
y SSD; es una configuración de prueba, no un requisito mínimo medido. Empezar
por un tramo corto, comparar el resultado con otro computador y después probar
una secuencia larga. Anotar memoria máxima, tiempo por fotograma, temperatura,
respuesta del visor y espacio de disco. El procesamiento y H.264/ProRes pueden
usar CPU; no se ofrece aceleración de video específica de Raspberry Pi.

El procesamiento limita las tareas pendientes y los lectores RAW simultáneos.
Eso no elimina el coste de revelar un DNG completo ni garantiza tiempo real.

## Registro de las pruebas de usuarios

En **Ayuda → Guardar diagnóstico de compatibilidad…** se puede guardar un JSON
con sistema, arquitectura y versiones de dependencias, sin rutas de originales
ni preferencias. Adjuntarlo a **Issues → Compartir una prueba** junto con:

1. Modelo del computador/Pi, RAM, versión exacta del sistema y archivo instalado.
2. Si abrió la interfaz, cargó originales, analizó, pausó/reanudó y guardó/reabrió.
3. Formato y dimensiones de originales, número de cuadros y duración del análisis.
4. Si exportó H.264 y ProRes, y si el archivo se reproduce correctamente.
5. Si volvió a abrir el mismo `.bisagra` y originales en otro sistema.

Desde el ejecutable también se puede usar `--diagnostico informe.json`, o
`--verificar-paquete informe.json` para la prueba sintética de la aplicación.
Esta última abre y cierra una sesión de prueba con preferencias temporales.

## Referencias

- [Plataformas de Qt 6.8](https://doc.qt.io/qt-6.8/supported-platforms.html).
- [Ruedas y Python admitido de PySide6 6.8.3](https://pypi.org/project/PySide6/6.8.3/#files).
- [Ruedas y fuentes de OpenCV 5.0.0.93](https://pypi.org/project/opencv-python-headless/5.0.0.93/#files).
- [Compatibilidad hacia delante de PyInstaller](https://pyinstaller.org/en/stable/usage.html#making-macos-apps-forward-compatible).
- [Inventario de servidores GitHub](https://github.com/actions/runner-images#available-images).
- [Raspberry Pi OS y sus arquitecturas](https://www.raspberrypi.com/documentation/computers/os.html).
- [Runtime de Flatpak](https://docs.flatpak.org/en/latest/basic-concepts.html).
