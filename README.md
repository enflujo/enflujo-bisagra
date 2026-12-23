# bisagra

Aplicación de escritorio de **Laboratorio EnFlujo** para estabilizar película digitalizada fotograma a fotograma usando referencias físicas del soporte, como sus perforaciones. Permite preparar referencias, calcular la estabilización, revisar cuadros inciertos y exportar medidas o video desde los originales.

**Versión del código: 0.1.2 · experimental.** Buscamos pruebas con otras capturas y retroalimentación. Las aplicaciones para Windows, Mac y Linux incluyen Python y sus bibliotecas: no tienes que instalarlos. Descarga una versión publicada desde **[Releases](https://github.com/enflujo/enflujo-bisagra/releases)**; cada publicación tiene enlaces separados para Windows, Mac Intel, Mac Apple Silicon y Linux x64/ARM64. Una versión del código puede estar todavía en construcción: la descarga está disponible cuando aparece en Releases.

## Qué archivo descargar

| Sistema | Descarga para usar la aplicación | Estado |
|---|---|---|
| Windows de 64 bits | **`bisagra-0.1.2-windows-x64.zip`** | ZIP portátil |
| Mac con Apple Silicon (M1 y posteriores) | **`bisagra-0.1.2-macos-arm64.dmg`** | Aplicación en DMG |
| Mac con Intel | **`bisagra-0.1.2-macos-x86_64.dmg`** | Aplicación en DMG |
| Linux Intel/AMD x64 | **`bisagra-0.1.2-linux-x86_64.flatpak`** | Experimental · Flatpak |
| Raspberry Pi / Linux ARM64 | **`bisagra-0.1.2-linux-arm64.flatpak`** | Experimental · requiere sistema de 64 bits |

En GitHub, busca el archivo de tu sistema en **Releases**. **Code → Download ZIP**, los archivos llamados «Source code», `bisagra-0.1.2-fuentes.zip`, `.whl` y el `.tar.gz` sin `linux-` son para desarrollo; no son la aplicación lista para abrir. Si la descarga de tu sistema no aparece en Releases, todavía no se ha publicado el binario de esa versión.

Windows usa una entrega **portátil** y Mac una aplicación que se arrastra a Aplicaciones. La versión instalada aparece en la cabecera y en **Ayuda → Acerca de bisagra**. Las aplicaciones descargables comprueban nuevas versiones una vez al día; puedes desactivar la comprobación automática o usar **Ayuda → Buscar actualizaciones**.

En Windows y Mac, la actualización se descarga y verifica dentro del programa. Pulsa **Descargar actualización** y después **Reiniciar e instalar**: bisagra guarda el proyecto, reemplaza la aplicación y vuelve a abrirlo. Si cancelas el guardado o todavía hay tareas activas, no se instala. Los proyectos y preferencias se conservan. **Ver cambios en GitHub** es opcional y compara ambas versiones. Las copias anteriores que aún no tienen este actualizador necesitan una descarga manual inicial.

La aplicación debe estar en una carpeta donde puedas escribir; en Mac, arrástrala primero a Aplicaciones. La actualización necesita espacio para la descarga, la aplicación nueva, un ayudante y el respaldo. El respaldo y el ayudante quedan en una carpeta `.bisagra-actualizacion-…` junto a la aplicación; puedes eliminar esa carpeta con bisagra cerrada después de comprobar la nueva versión. Si falla el reemplazo, el actualizador restaura la aplicación anterior. Las sesiones desde código fuente se actualizan mediante Git.

## Abrir en Windows: tres pasos

1. Descarga **`bisagra-0.1.2-windows-x64.zip`**.
2. Haz clic derecho sobre el ZIP y elige **Extraer todo**.
3. Entra en la carpeta extraída `bisagra` y abre **`bisagra.exe`** con doble clic.

No necesitas una terminal ni permisos de administrador. Extrae el ZIP completo: mantén la carpeta `_internal` junto a `bisagra.exe` y no abras el programa desde dentro del ZIP.

El ejecutable todavía no tiene firma digital; Windows puede mostrar un aviso de editor desconocido. Comprueba que descargaste el archivo de la publicación de este proyecto. No necesitas permisos de administrador ni desactivar el antivirus.

## Instalar en Mac: tres pasos

1. En **Acerca de este Mac**, comprueba si tu equipo tiene un chip Apple o un procesador Intel y descarga el `.dmg` correspondiente.
2. Abre el `.dmg` y arrastra **bisagra** a **Aplicaciones**.
3. Expulsa el disco **bisagra** y abre la aplicación desde **Aplicaciones**.

El objetivo mínimo es macOS 12 Monterey. Se comprueban los mínimos de todas las bibliotecas incluidas; CI ejecuta la aplicación en macOS 15. Falta validarla en Monterey y en otros equipos reales; se ofrece como experimental. Esta entrega no tiene certificado Developer ID ni notarización de Apple, por lo que macOS puede bloquear la primera apertura. Si confías en la procedencia del archivo, consulta el procedimiento de **Privacidad y seguridad → Abrir igualmente** en la [guía de Apple](https://support.apple.com/es-es/102445).

Consulta [MACOS.md](docs/MACOS.md) para construcción, verificación y descarga desde Actions.

## Instalar en Linux y Raspberry Pi

Usa el Flatpak para Intel/AMD x64 o ARM64 según tu sistema. Raspberry Pi necesita un sistema de 64 bits con escritorio. La primera instalación descarga el runtime de Flatpak. Guarda el proyecto y cierra bisagra para instalar una actualización; en Linux la aplicación abre la descarga y no reemplaza archivos en uso. Consulta [LINUX.md](docs/LINUX.md) y el [alcance de las verificaciones](docs/COMPATIBILIDAD.md).

También hay archivos `linux-*.tar.gz` para sistemas con glibc 2.39 o posterior; extrae toda la carpeta y abre `bisagra/bisagra`.

## Preparar la exportación de video

Los paquetes autónomos de Windows, Mac y Linux incluyen **FFmpeg y ffprobe 9.1**, compilados desde fuentes fijadas. Las vistas en movimiento y la exportación funcionan sin descargar ni configurar herramientas adicionales. bisagra utiliza siempre la copia incluida, aunque haya otra versión instalada en el computador.

No necesitas DaVinci Resolve ni una GPU para exportar; Resolve solo interviene si eliges una entrega para Fusion. NVENC en Windows requiere una GPU y un controlador NVIDIA compatibles; H.264 por CPU y ProRes funcionan sin ella.

En **Exportar video → Archivos · formatos y calidad** puedes seleccionar varios formatos para una sola operación, configurar calidad y velocidad de H.264 y exportar muestras con los ajustes finales. Los derivados comparten el procesamiento de cada original y se verifican antes de publicarse. Consulta [la guía de uso](docs/GUIA_USO.md).

Si ejecutas bisagra desde fuentes con Python, puedes configurar tus herramientas en **Proyecto → Preparar funciones de video…**. Consulta [FFMPEG.md](docs/FFMPEG.md) para versiones, compilación y verificación.

Consulta [PORTABLE_WINDOWS.md](docs/PORTABLE_WINDOWS.md) para más detalles.

## Primera estabilización

1. En **Fuente**, elige la carpeta de imágenes originales y carga la secuencia.
2. Elige un fotograma claro y pulsa **Detectar referencias**. Comprueba que los recuadros señalen perforaciones u otras referencias físicas de la película.
3. En **Estabilización**, selecciona un tramo corto y pulsa **Empezar estabilización**. Puedes usar **Pausar** y **Continuar** junto a la barra de progreso.
4. En **Revisión**, comprueba los cuadros pendientes y guarda los ajustes necesarios.
5. En **Exportar video** o **Exportar datos**, elige el formato y la carpeta de destino.

Para buscar perforaciones en otras posiciones del encuadre, dibuja recuadros
con margen sobre el soporte físico y pulsa **Detectar dentro de los recuadros**.
Puedes activar **Comparar referencias vecinas** para evaluar el cuadro elegido
y hasta dos contiguos. La aplicación muestra y guarda la referencia efectiva.

Para retomar el trabajo otro día, usa **Proyecto → Guardar**. Más adelante podrás abrir el archivo `.bisagra` desde **Proyecto → Abrir** o **Abrir reciente**. Los proyectos y análisis se guardan de forma predeterminada en **Documentos → bisagra**; también puedes elegir otro destino.

Los originales se leen; las salidas deben ir en otra carpeta. Al guardar, el `.bisagra` incorpora las medidas, revisiones y calibración del análisis. Para llevarlo a otro computador, copia el proyecto guardado y las mismas fotos; al abrirlo podrás indicar su nueva carpeta, o usar **Proyecto → Reubicar originales…**, sin repetir la estabilización. Los proyectos antiguos deben guardarse de nuevo donde todavía estén el análisis y los originales para incorporar las medidas. La aplicación guarda el avance del análisis incluso antes de guardar un proyecto.

**Proyecto → Almacenamiento y caché** permite revisar el espacio generado, seleccionar varios trabajos y limpiar vistas regenerables o eliminar análisis con confirmación. Un análisis borrado pierde sus medidas y revisiones; la caché se puede regenerar.

Consulta la [guía de uso](docs/GUIA_USO.md) para preparación de imagen, selección de referencias, revisión, exportación parcial y almacenamiento.

## Alcance de esta versión

- Se admiten secuencias DNG, PNG, TIFF y JPEG; el lector RAW tiene restricciones de geometría y tipo de sensor. No todos los archivos con esas extensiones son equivalentes ni están comprobados.
- El motor utiliza evidencia física de la película. Una perforación recortada o una captura sin overscan necesita evidencia visible suficiente; los cuadros ambiguos quedan para revisión.
- La lectura RAW puede ser lenta. La cadencia del visor no garantiza reproducción en tiempo real ni cambia las medidas calculadas.
- La entrega a Fusion es experimental. Su disponibilidad depende de la edición y las capacidades de scripting de Resolve; no se presenta como integración certificada en todas las instalaciones.
- No se incluyen películas de prueba, resultados locales ni Resolve. Los paquetes autónomos incorporan Python, sus bibliotecas y FFmpeg/ffprobe con sus fuentes y licencias.

## Ayudar a probar

Puedes adjuntar **Ayuda → Guardar diagnóstico de compatibilidad…** para identificar sistema y bibliotecas sin rutas de originales. Usa **Issues** de este repositorio para informar errores, proponer mejoras o contar cómo funcionó con otra captura. Las plantillas solicitan la versión, sistema operativo, formato, pasos y resultado esperado. Un tramo corto y un ejemplo que tengas permiso para compartir ayudan más que una bobina completa. Revisa las rutas y los datos personales antes de adjuntar archivos.

Para contribuir al código, consulta [CONTRIBUTING.md](CONTRIBUTING.md). Los cambios de esta entrega están en [CHANGELOG.md](CHANGELOG.md), y la preparación y verificación de publicaciones en [docs/PUBLICACION.md](docs/PUBLICACION.md).

## Para desarrollo y publicación

La instalación desde fuentes requiere Python 3.13 y está explicada en [CONTRIBUTING.md](CONTRIBUTING.md). **Abrir bisagra.vbs** es un lanzador de desarrollo que necesita el entorno `.venv` preparado; no es el instalador para usuarios.

Los pushes a **`main`** y las pull requests ejecutan **Pruebas**. Para publicar, usa **Actions → Publicar version → Run workflow** sobre `main`: elige **normal** (Latest, también en `0.x`) o **prueba** (Pre-release), e incremento **patch**, **minor** o **major**. El bot gestiona la versión, el historial y las descargas verificadas para cinco destinos.

Escribe mensajes de commit descriptivos: serán las notas públicas de cambios. Antes de seguir trabajando, integra el commit de versión del bot con `git pull --ff-only`.

Para probar una construcción sin publicar, usa **Actions → Construir descargables → Run workflow** y elige un sistema o todos. Esas descargas quedan en **Artifacts**. Los paquetes locales quedan en **`dist/`** y no se suben con el código. Consulta [la guía de publicación](docs/PUBLICACION.md) para el flujo completo y la recuperación de errores.

## Organización

Para leer y editar el código, consulta la [guía de desarrollo](docs/DESARROLLO.md):
incluye el recorrido de un fotograma, las responsabilidades de cada módulo y los
comandos de formato y comprobación.

| Carpeta | Contenido |
|---|---|
| `bisagra/` | Motor, geometría, lectores y contratos de medidas |
| `bisagra_escritorio/` | Interfaz Qt, proyectos, revisión y exportación |
| `tests/` | Pruebas sintéticas y simulaciones Lua |
| `herramientas/` | Corredor de pruebas, preparación de publicaciones e investigación |
| `experimentos/` | Ensayos de desarrollo separados del flujo habitual |
| `ejemplos/` | Perfiles de referencia que deben adaptarse a cada captura |
| `docs/` | Guía actual, publicación e informes históricos identificados como tales |

Los directorios `results/`, `proyectos/`, `archivo_local/`, `datos_locales/` y los entornos y cachés se excluyen de Git y de los paquetes publicados.

## Licencia

El código se distribuye bajo la [licencia MIT](LICENSE). Las bibliotecas y herramientas externas conservan sus propias licencias; consulta [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). El uso de una biblioteca no convierte su licencia en MIT.
