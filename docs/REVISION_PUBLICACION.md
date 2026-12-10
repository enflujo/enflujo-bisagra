# Revisión de la primera publicación

**Actualización de instalación:** los paquetes autónomos incorporan Python, las bibliotecas de la aplicación y FFmpeg/ffprobe 9.1 compilados desde fuentes fijadas. La verificación usa el PATH del sistema sin herramientas de desarrollo, comprueba interfaz, análisis, continuación y firma del motor, y codifica y decodifica muestras H.264 y ProRes con las herramientas incluidas. Consulta [PORTABLE_WINDOWS.md](PORTABLE_WINDOWS.md) y [FFMPEG.md](FFMPEG.md). El ejecutable no tiene firma digital; la prueba local no sustituye probarlo en otros computadores.

2 de diciembre de 2026. Versión preparada: **bisagra 0.1.0**.

**Preparación de Mac:** GitHub Actions está configurado para construir y comprobar DMG nativos para Apple Silicon e Intel, además del portátil Windows. El verificador monta el DMG y prueba una copia de la aplicación. Esta preparación se ha revisado desde Windows: todavía falta la primera ejecución real en GitHub y una apertura descargada en Mac. Consulta [MACOS.md](MACOS.md). No se añade notarización ni actualización automática.

El proyecto está preparado para compartirse como una primera versión experimental de código abierto y recibir retroalimentación. Esta conclusión corresponde al código y los paquetes revisados localmente en Windows de 64 bits; no anuncia una Release ya publicada ni certifica otras capturas o plataformas.

## Trabajo realizado

- Se separaron aplicación, pruebas, herramientas, ejemplos e informes históricos. Las notas de sesión y los recursos locales no utilizados quedaron fuera de la selección pública.
- Se excluyeron resultados, proyectos personales, originales, medios, entornos, cachés y archivos de credenciales de Git y de los paquetes.
- Se conservó la licencia MIT existente. Bisagra usa su propia identidad, proyectos `.bisagra` y firma de motor, sin adaptadores para los nombres anteriores. El cambio de identidad no modifica el algoritmo de estabilización.
- Se añadieron instalación desde cero, contribuciones, cambios de versión, avisos de dependencias, plantillas de errores y retroalimentación, y un workflow de pruebas y construcción para GitHub.
- La revisión de selección pública comprobó sintaxis Python, JSON, enlaces locales de Markdown, tipos y tamaños de archivo y patrones conocidos de credenciales. No encontró coincidencias de esos patrones en los archivos seleccionados.
- Se protegieron los finales de línea del código en Git, porque la reanudación de un análisis de bisagra comprueba huellas de sus bytes.

## Verificación local

| Comprobación | Resultado |
|---|---|
| Pruebas después de reorganizar el espacio de trabajo | 190 ejecutadas, sin fallos ni omisiones |
| Pruebas desde una copia extraída del ZIP público con dependencias descargadas en un entorno nuevo | 190 ejecutadas, sin fallos ni omisiones |
| Dependencias públicas de ejecución | Descarga e instalación de las versiones fijadas desde PyPI |
| `pip check` en el entorno de verificación | Sin requisitos rotos |
| Construcción de sdist y wheel | Correcta; wheel construido desde el sdist |
| `twine check` | Metadatos correctos para wheel y sdist |
| CLI desde el wheel instalado y fuera de las fuentes | Ayuda disponible |
| Interfaz desde el wheel instalado y fuera de las fuentes | Abre y cierra correctamente |
| Recursos del paquete | SVG, JSON y cuatro plantillas Lua presentes |
| Contenido de ZIP, sdist y wheel | Sin películas, proyectos personales, fuentes tipográficas, entornos ni resultados locales |

Los informes detallados, inventario y huellas de esta comprobación se guardan en `results/publicacion/`, que es local y no se publica. Los artefactos públicos se generan en `dist/`.

## Alcance de la publicación

La instalación comprobada usa Python 3.14 en Windows. El wheel es un paquete Python propio; no es un ejecutable autónomo. Las dependencias nativas se instalan por separado mediante pip, y FFmpeg/ffprobe se necesitan para las funciones de video. Resolve no es requisito para analizar o exportar video convencional.

Falta ejecutar el workflow en el repositorio remoto después de subirlo y recoger pruebas en otros computadores. macOS/Linux, otras capturas y las distintas ediciones de Fusion/Resolve necesitan validación antes de anunciarlos como compatibles. Las pruebas sintéticas y de instalación no sustituyen esa retroalimentación.

Para publicar, seguir [PUBLICACION.md](PUBLICACION.md). No se creó ningún repositorio remoto ni se subieron archivos durante esta preparación.
