# FFmpeg incluido en bisagra

Los paquetes autónomos incluyen FFmpeg y ffprobe **9.1**. La receta está en [construir_ffmpeg.py](../herramientas/construir_ffmpeg.py): fija las URL y SHA-256 de FFmpeg, x264 (commit `31e19f92f00c7003fa115047ce50978bc98c3a0d`) y nv-codec-headers 13.0.19.0. No descarga «latest» ni toma ejecutables del PATH de quien empaqueta.

Se compilan bibliotecas estáticas, sin detección automática de dependencias externas ni acceso de red. Se habilitan libx264 y los componentes internos de FFmpeg, incluidos ProRes y los filtros utilizados por bisagra. En Windows se habilita NVENC; su uso requiere hardware y controlador NVIDIA compatibles. Las pruebas no pueden garantizar resultados idénticos entre GPU, controladores y sistemas distintos.

La aplicación autónoma usa rutas absolutas a su copia interna. No aplica una preferencia antigua ni sustituye silenciosamente un paquete incompleto por herramientas del sistema. La ejecución desde fuentes conserva la configuración manual.

## Construcción

En Windows, prepara MSYS2 UCRT64 con `make`, `mingw-w64-ucrt-x86_64-gcc`, `mingw-w64-ucrt-x86_64-nasm` y `mingw-w64-ucrt-x86_64-pkgconf`. Desde esa consola, en la raíz de bisagra y con el entorno Python preparado:

```sh
.venv/Scripts/python.exe -B -m herramientas.construir_ffmpeg
```

En Mac, instala las herramientas de línea de comandos de Xcode, NASM y pkg-config:

```sh
brew install nasm pkg-config
.venv/bin/python -B -m herramientas.construir_ffmpeg
```

En Linux se necesitan compilador C/C++, make y pkg-config; NASM solo en x86_64. La receta 2 fija macOS 12.0 en Mac y admite Linux ARM64 sin exigir NASM.

Después ejecuta `herramientas.construir_portable` y `herramientas.verificar_portable` con ese mismo Python. El flujo de GitHub Actions prepara estas herramientas y compila en cada arquitectura nativa.

Los resultados quedan en `results/ffmpeg/video/`. El constructor del paquete exige la receta y las huellas esperadas. Reutiliza una compilación verificada; si cambias la receta, genera una carpeta nueva moviendo la anterior fuera de `results/ffmpeg/`. No se promete identidad binaria entre compiladores distintos.

## Contenido y verificación

Dentro de `_internal/video/` (Windows/Linux) o `Contents/Resources/video/` (Mac) se incluyen:

- `bin/`: FFmpeg y ffprobe.
- `VERSION.json`: versión, arquitectura, SHA-256 de fuentes y binarios y comandos de compilación.
- `fuentes/`: archivos originales completos utilizados para compilar.
- `licencias/`: licencias de FFmpeg, x264 y las cabeceras NVENC.

FFmpeg con libx264 se distribuye bajo GPLv2 o posterior como herramienta independiente; el código propio de bisagra conserva MIT. Las bibliotecas multimedia de Qt mantienen sus propios avisos. Consulta las [condiciones de FFmpeg](https://ffmpeg.org/legal.html).

La verificación del paquete se ejecuta sin Python ni FFmpeg de desarrollo en el PATH. Exige las versiones declaradas, codifica muestras H.264, ProRes 422 HQ y ProRes 4444, comprueba sus metadatos con ffprobe y decodifica todos los cuadros. En Windows comprueba también que exista el codificador NVENC, sin exigir una GPU en el equipo de construcción.
