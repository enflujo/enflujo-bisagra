# Usar bisagra sin instalar Python

La versión portátil de Windows es un ZIP con `bisagra.exe` y una carpeta `_internal`. Extrae todo el contenido y abre el ejecutable con doble clic. No necesita Python instalado, una terminal ni permisos de administrador.

Descarga el archivo terminado en **`-windows-x64.zip`** desde Releases. Los ZIP de fuentes y el wheel son para quienes quieren trabajar con Python o con el código. Mantén `_internal` junto al ejecutable y no intentes abrirlo directamente desde el ZIP sin extraer.

Los proyectos y los análisis se guardan por defecto en **Documentos → bisagra**. La aplicación no escribe los trabajos dentro de `_internal`. Puedes elegir otra carpeta de salida en Estabilización y gestionar el espacio desde **Proyecto → Almacenamiento y caché**.

## Funciones de video

La lectura de imágenes, el análisis, la revisión y los datos de estabilización no necesitan FFmpeg. Para exportar video o preparar vistas en movimiento:

1. Abre **Proyecto → Preparar funciones de video…**.
2. Pulsa **Abrir descargas de FFmpeg…**. La página oficial enlaza proveedores de compilaciones para Windows. Elige un paquete ZIP y extráelo completo.
3. Pulsa **Elegir FFmpeg…** y selecciona `ffmpeg.exe` en esa carpeta. `ffprobe.exe` debe estar junto a él.

La aplicación comprueba que los dos programas puedan ejecutarse y recuerda la carpeta. No modifica el `PATH` del sistema. Si más adelante mueves o borras esa carpeta, vuelve a seleccionarla. Si ambos programas ya estaban disponibles, este paso no hace falta. Al exportar video, la aplicación también ofrece esta configuración si falta.

## Publicación experimental

El ejecutable todavía no está firmado digitalmente. Windows puede advertir que desconoce al editor: comprueba el origen y la huella de la descarga. No es necesario desactivar el antivirus o ejecutar como administrador.

El paquete se comprueba con imágenes sintéticas y con el `PATH` reducido a las carpetas de Windows, sin Python ni FFmpeg localizables por ese medio. La comprobación abre la interfaz, realiza un análisis y continúa desde las medidas guardadas. Eso no sustituye la prueba en otro computador o con otra captura RAW.

## Construir la versión portátil

Esta sección es para mantenimiento, no para el uso habitual. Desde un entorno de desarrollo en Windows de 64 bits:

```powershell
python -m pip install ".[escritorio,desarrollo,empaquetado]"
python -B -m herramientas.probar
python -B -m herramientas.construir_portable
python -B -m herramientas.verificar_portable
```

El resultado es `dist/bisagra-0.1.0-windows-x64.zip` y un archivo de huella SHA-256. Los archivos intermedios quedan en `results/empaquetado/`, excluido de Git. Se usa una carpeta con bibliotecas compartidas, fuentes del motor requeridos por sus firmas y avisos de dependencias; no es un único ejecutable que se extraiga en cada apertura.

El código de la aplicación sigue bajo MIT. Las bibliotecas incluidas mantienen sus propias licencias: consulta `licencias/` dentro del ZIP y [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md).
