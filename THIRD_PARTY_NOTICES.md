# Dependencias y recursos externos

La licencia MIT de este repositorio cubre su código propio. Las dependencias y las herramientas externas conservan sus licencias, avisos y componentes nativos. Los archivos fuente y el wheel propio no contienen sus binarios. El ZIP portátil de Windows incorpora Python y las bibliotecas necesarias; sus avisos se incluyen en `licencias/`.

| Componente | Uso | Licencia / referencia primaria |
|---|---|---|
| NumPy | Operaciones numéricas | [Licencias de NumPy](https://github.com/numpy/numpy/blob/main/LICENSE.txt); incluye avisos de componentes adicionales |
| OpenCV / opencv-python-headless | Lectura y geometría de imagen | [OpenCV](https://github.com/opencv/opencv/blob/4.x/LICENSE), [distribución Python](https://github.com/opencv/opencv-python/blob/4.x/LICENSE.txt) |
| rawpy | Lectura RAW | [MIT](https://github.com/letmaik/rawpy/blob/main/LICENSE); sus wheels incluyen [LibRaw bajo LGPL 2.1](https://github.com/letmaik/rawpy/blob/main/LICENSE.LibRaw) y avisos propios |
| tifffile | Lectura TIFF | [BSD-3-Clause](https://github.com/cgohlke/tifffile/blob/master/LICENSE) |
| Pillow | Imágenes auxiliares | [MIT-CMU y avisos de sus componentes](https://github.com/python-pillow/Pillow/blob/main/LICENSE) |
| PySide6 / Qt | Interfaz y multimedia | [LGPLv3/GPL o licencia comercial, según componente y distribución](https://doc.qt.io/qtforpython-6/licenses.html) |
| Matplotlib | Investigación y pruebas de desarrollo | [Licencias del proyecto](https://matplotlib.org/stable/project/license.html); no es requisito de la aplicación habitual |
| FFmpeg / ffprobe | Vistas y exportación de video | [Condiciones según la compilación](https://ffmpeg.org/legal.html); incluidos como ejecutables separados, compilados con x264 bajo GPLv2 o posterior |
| DaVinci Resolve / Fusion | Destino opcional de entregas | Software de Blackmagic Design instalado por el usuario; no se distribuye en este proyecto |

El logotipo `enflujo.svg` se suministró como recurso de identidad de EnFlujo. La interfaz utiliza fuentes disponibles en el sistema mediante Qt; no distribuye Segoe UI ni otra fuente de Microsoft. La fuente `EnFlujoRegular.otf` del desarrollo local no se utiliza en la interfaz vigente y se excluyó de esta publicación.

Los informes históricos contienen referencias a otras investigaciones y proyectos; una referencia no implica incorporación de su código. Si se añade código o un recurso de otro proyecto, deben incorporarse sus avisos y comprobarse sus condiciones antes de distribuirlo.

El ZIP portátil incluye avisos de las distribuciones de NumPy, OpenCV, rawpy, tifffile, Pillow, PySide6, Shiboken y Python. `licencias/ORIGENES.json` identifica las versiones y las páginas de los proveedores y de sus fuentes. Las bibliotecas compartidas permanecen en `_internal`; pueden sustituirse por compilaciones compatibles. La aplicación se puede reconstruir con el código y el procedimiento público de empaquetado.

PyInstaller permite distribuir los ejecutables generados bajo la licencia de la aplicación, respetando las licencias de sus dependencias: [licencia y excepción de PyInstaller](https://pyinstaller.org/en/stable/license.html). Se incluyen FFmpeg y ffprobe 9.1 con x264 fijado y cabeceras NVENC en Windows. Sus archivos fuente originales, licencias, SHA-256 y comandos de compilación se distribuyen dentro de `video/` en `_internal` (Windows) o `Contents/Resources` (macOS). Se ejecutan como procesos independientes. Consulta [la receta](docs/FFMPEG.md). Las bibliotecas multimedia de Qt conservan los avisos de su distribución. Los enlaces y los inventarios no sustituyen los textos de licencia incluidos.
