# Usar bisagra sin instalar Python

La versión portátil de Windows es un ZIP con `bisagra.exe` y una carpeta `_internal`. Extrae todo el contenido y abre el ejecutable con doble clic. No necesita Python instalado, una terminal ni permisos de administrador.

Descarga el archivo terminado en **`-windows-x64.zip`** desde Releases. Los ZIP de fuentes y el wheel son para quienes quieren trabajar con Python o con el código. Mantén `_internal` junto al ejecutable y no intentes abrirlo directamente desde el ZIP sin extraer.

Los proyectos y los análisis se guardan por defecto en **Documentos → bisagra**. La aplicación no escribe los trabajos dentro de `_internal`. Puedes elegir otra carpeta de salida en Estabilización y gestionar el espacio desde **Proyecto → Almacenamiento y caché**.

## Funciones de video

El ZIP incluye FFmpeg y ffprobe 9.1. No necesitas descargarlos ni seleccionarlos: bisagra usa su copia incluida para las vistas en movimiento y la exportación. La versión, los SHA-256, las opciones de compilación, las fuentes y las licencias se encuentran en `_internal/video/`.

H.264 por CPU y ProRes funcionan sin GPU. NVENC necesita una GPU y un controlador NVIDIA compatibles. Consulta [FFMPEG.md](FFMPEG.md) para reproducir la compilación.

## Publicación experimental

El ejecutable todavía no está firmado digitalmente. Windows puede advertir que desconoce al editor: comprueba el origen y la huella de la descarga. No es necesario desactivar el antivirus o ejecutar como administrador.

El paquete se comprueba con imágenes sintéticas y con el `PATH` reducido a las carpetas de Windows, sin Python ni FFmpeg de desarrollo localizables por ese medio. La comprobación abre la interfaz, realiza un análisis, continúa desde las medidas guardadas y codifica y decodifica muestras H.264 y ProRes con las herramientas incluidas. Eso no sustituye la prueba en otro computador o con otra captura RAW.

## Construir la versión portátil

Esta sección es para mantenimiento, no para el uso habitual. Desde un entorno de desarrollo en Windows de 64 bits:

```powershell
python -m pip install ".[escritorio,desarrollo,empaquetado]"
python -B -m herramientas.probar
# Compila primero FFmpeg desde MSYS2 UCRT64; consulta FFMPEG.md.
python -B -m herramientas.construir_portable
python -B -m herramientas.verificar_portable
```

El resultado es `dist/bisagra-0.1.0-windows-x64.zip` y un archivo de huella SHA-256. Los archivos intermedios quedan en `results/empaquetado/`, excluido de Git. Se usa una carpeta con bibliotecas compartidas, fuentes del motor requeridos por sus firmas y avisos de dependencias; no es un único ejecutable que se extraiga en cada apertura.

El código de la aplicación sigue bajo MIT. Las bibliotecas incluidas mantienen sus propias licencias: consulta `licencias/` dentro del ZIP y [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md).
