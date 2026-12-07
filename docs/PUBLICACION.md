# Preparar una publicación

La entrega para usuarios de Windows es ahora `bisagra-0.1.0-windows-x64.zip`: se extrae y se abre `bisagra.exe`. El ZIP de fuentes y el wheel se mantienen para desarrollo. Consulta [PORTABLE_WINDOWS.md](PORTABLE_WINDOWS.md) para construir y verificar el ejecutable, sus avisos de dependencias y la configuración guiada de video. Antes de adjuntar el portátil a una Release, ejecuta `python -m herramientas.verificar_portable` sobre la construcción que vas a compartir.

La primera entrega pública se prepara como **bisagra 0.1.0**, experimental y orientada a retroalimentación. El sistema comprobado localmente es Windows de 64 bits con Python 3.14. La preparación local no crea un repositorio remoto ni una Release por sí sola.

## Comprobaciones reproducibles

1. Instalar desde el código en un entorno nuevo: `python -m pip install ".[escritorio,desarrollo]"`.
2. Ejecutar `python -B -m herramientas.probar`. Conservar el resumen y distinguir las pruebas omitidas por herramientas opcionales.
3. Ejecutar `python -m build` y `python -m twine check dist/*.whl dist/*.tar.gz`.
4. Ejecutar `python -m herramientas.preparar_publicacion`. Esta herramienta revisa los archivos públicos y crea un ZIP de fuentes e inventario con huellas SHA-256. Rechaza medios y archivos locales en la selección pública, así como patrones de credenciales conocidos. La revisión automática no garantiza detectar todos los secretos.
5. Instalar el wheel en un entorno nuevo, fuera de la raíz de fuentes; ejecutar `bisagra --ayuda` y abrir/cerrar la interfaz. Comprobar que los recursos SVG, JSON y Lua están incluidos.
6. Probar un tramo propio: detectar, analizar, pausar/continuar, revisar, guardar/reabrir proyecto y exportar. El ensayo sintético no certifica cualquier captura ni todas las ediciones de Resolve.

## Contenido público y contenido local

El repositorio incluye los dos paquetes de aplicación, pruebas, herramientas, experimentos, ejemplos, documentación, licencia y configuración de GitHub. La aplicación instalada incluye solo los paquetes de producción y sus recursos necesarios.

No se incluyen `results/`, `proyectos/`, `archivo_local/`, `datos_locales/`, entornos virtuales, cachés, originales, videos de trabajo, archivos de proyecto personales ni credenciales. `archivo_local/` conserva notas de sesión y recursos no utilizados del desarrollo previo. La tipografía OTF no utilizada se conserva allí y no entra en Git, wheel, sdist o ZIP público.

Los scripts de investigación se separaron en `herramientas/investigacion/`; algunos dependen de datos y resultados no distribuidos. Los informes en `docs/historial/` describen ensayos en sus fechas, usan denominaciones anteriores y no certifican el estado actual. La guía vigente es [GUIA_USO.md](GUIA_USO.md) y la entrada para nuevas personas es [README.md](../README.md).

## Subir a GitHub

Cuando se haya revisado el contenido preparado, crear un repositorio llamado `bisagra` en la cuenta u organización elegida. Antes de hacerlo público, revisar `git status`, los archivos que se van a subir y los avisos de terceros. La licencia MIT ya existente se conserva; el historial remoto inicial debe contener exclusivamente archivos públicos.

Configurar el remoto y subir la rama `main`. Comprobar la ejecución real de GitHub Actions: la verificación local de los archivos del workflow no equivale a haber ejecutado CI en GitHub. **Pruebas** ejecuta la suite completa en Windows por cada cambio en `main` y cada pull request, sin construir aplicaciones. Las ejecuciones anteriores de la misma rama se cancelan cuando llega una nueva.

Para preparar una descarga sin repetir las tres construcciones, usar **Actions → Construir descargables → Run workflow** y elegir `windows`, `macos-arm64`, `macos-x86_64` o `todos`. La suite completa es opcional en el formulario; la comprobación del paquete construido se ejecuta siempre. Para una versión pública, subir una etiqueta como `v0.1.0`: el workflow comprueba que coincida con `pyproject.toml`, ejecuta la suite completa en cada sistema y construye Windows x64, macOS 15 Apple Silicon y macOS 15 Intel. Los artefactos se conservan solo después de que pase su verificación. Para Mac, consultar [MACOS.md](MACOS.md).

Crear después una Release experimental con la etiqueta `v0.1.0`, el alcance y las limitaciones de [CHANGELOG.md](../CHANGELOG.md), instrucciones de instalación y el ZIP de fuentes verificado. Si se adjunta el wheel, aclarar que requiere Python 3.14 y que no es un instalador autónomo. No subir la carpeta local de resultados ni un entorno virtual.

Descargar de la ejecución correcta los artefactos `bisagra-windows-x64`, `bisagra-macos-arm64` y `bisagra-macos-x86_64`. Extraer los ZIP contenedores de Actions y adjuntar a la Release el ZIP portátil de Windows, los dos DMG y sus archivos `.sha256`. Las fuentes y paquetes Python se repiten por sistema: elegir un solo juego de la misma revisión. Probar la apertura real de los archivos descargados antes de anunciarlos como disponibles; no publicar un DMG cuyo trabajo de CI haya fallado.

## Lo que sigue pendiente de la comunidad

- Pruebas de instalación e interacción en otros computadores y capturas.
- Confirmar comportamiento en macOS/Linux antes de anunciarlos como plataformas soportadas.
- Validación de bobinas largas, RAW y referencias difíciles con ejemplos reproducibles.
- Comprobaciones gráficas de Fusion en cada edición y versión que se quiera declarar compatible.
- Un instalador autónomo, si se decide ofrecerlo, con su distribución y avisos de dependencias revisados.
