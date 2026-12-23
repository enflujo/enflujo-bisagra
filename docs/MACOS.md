# bisagra para Mac

## Instalar y usar

En **Acerca de este Mac**, «Chip Apple» corresponde a `arm64` y «Procesador Intel» a `x86_64`. Descarga el DMG correspondiente desde Releases, ábrelo y arrastra **bisagra** a **Aplicaciones**. Expulsa el disco y abre bisagra desde Aplicaciones. Python y las dependencias vienen incluidos.

El objetivo mínimo de esta construcción es macOS 12 Monterey. El workflow usa macOS 15 y audita todos los binarios del bundle para rechazar bibliotecas con un mínimo superior a 12. La ejecución en Monterey y otros computadores sigue pendiente; estos destinos son experimentales. Consulta [COMPATIBILIDAD.md](COMPATIBILIDAD.md). Los archivos se llaman `bisagra-0.1.2-macos-arm64.dmg` y `bisagra-0.1.2-macos-x86_64.dmg`.

No se utiliza una cuenta de pago de Apple: la aplicación tiene firma local ad hoc para la integridad del bundle, pero no certificado Developer ID ni notarización. Esto no evita Gatekeeper. Si macOS bloquea la primera apertura y confías en el origen de la descarga, sigue la [guía oficial de Apple](https://support.apple.com/es-es/102445) para autorizar esa aplicación desde Privacidad y seguridad. No es necesario desactivar globalmente la protección del sistema.

FFmpeg y ffprobe 9.1 vienen incluidos y se usan automáticamente para las vistas y la exportación. No necesitas descargarlos ni configurarlos. Los proyectos usan `.bisagra`; la guía de trabajo está en [GUIA_USO.md](GUIA_USO.md).

## Generar con GitHub Actions

Los pushes y las pull requests ejecutan pruebas en Windows y Linux x64/ARM64; no publican una Release. La publicación se inicia manualmente desde **Actions → Publicar version → Run workflow**, eligiendo canal e incremento de versión según [PUBLICACION.md](PUBLICACION.md). La Release aparece públicamente cuando las pruebas y los cinco destinos pasan su verificación.

Para obtener una construcción de prueba sin publicar, entra en **Actions → Construir descargables → Run workflow** y elige `macos-arm64` (Apple Silicon), `macos-x86_64` (Intel) o `todos`. El destino predeterminado del formulario es Windows; selecciona el Mac que necesitas.

La publicación manual reutiliza **Construir descargables** y ejecuta la suite completa en todos los destinos. Cada paquete se construye y verifica siempre en su sistema nativo: Mac Apple Silicon (`macos-15`) y Mac Intel (`macos-15-intel`). En una construcción independiente puedes activar **pruebas_completas** para repetir la suite en los destinos elegidos. Las etiquetas de versión las crea el bot; no las edites a mano. Las etiquetas de máquinas siguen el [inventario oficial de GitHub](https://github.com/actions/runner-images#available-images).

Cada trabajo selecciona ruedas para macOS 12, compila OpenCV 5 para Monterey, instala las dependencias fijadas, construye fuentes y paquetes Python, empaqueta la aplicación y prueba el resultado. La suite completa se añade en las condiciones descritas arriba. Los DMG se crean con `hdiutil` y contienen `bisagra.app` y un acceso a Aplicaciones. Las licencias están dentro del bundle, en `Contents/Resources/licencias`.

La versión fijada de rawpy ofrece un wheel para Apple Silicon, pero no para Intel. En Intel, pip compila el paquete fuente con LibRaw incluido, CMake y las herramientas de Xcode del runner. Esa compilación y su empaquetado deben completar la primera ejecución de CI antes de declarar disponible la entrega Intel. Para construir localmente en un Mac Intel se necesitan las herramientas de línea de comandos de Xcode (`xcode-select --install`).

La verificación comprueba la imagen, la monta en modo de solo lectura, copia la aplicación a una carpeta temporal y comprueba su firma. Ejecuta esa copia sin Python ni FFmpeg de desarrollo en PATH: abre la interfaz, analiza imágenes sintéticas, pausa y continúa, guarda/reabre un proyecto, compara la firma del motor con las fuentes y codifica y decodifica muestras H.264 y ProRes con las herramientas incluidas. El volumen se desmonta incluso si la prueba falla.

En una ejecución correcta, descarga **Artifacts → bisagra-macos-arm64** o **bisagra-macos-x86_64**. GitHub entrega un ZIP contenedor: extráelo para obtener el `.dmg` y su `.sha256`. Los informes se conservan por separado como `bisagra-informes-…`. Los artefactos de Actions no se publican automáticamente como una Release y su conservación es temporal.

**Publicar version** descarga los paquetes verificados de esa misma ejecución, comprueba sus SHA-256 y los adjunta a la Release con una tabla de descargas. Sigue siendo necesario probar en otro Mac el archivo descargado, incluida la primera apertura con Gatekeeper: la prueba de CI no reproduce la cuarentena de una descarga del navegador.

## Construir en un Mac

Con Python 3.13 de la arquitectura de destino, desde la raíz:

```sh
python3.13 -m venv .venv
MACOSX_DEPLOYMENT_TARGET=12.0 .venv/bin/python -B -m herramientas.preparar_dependencias
.venv/bin/python -B -m herramientas.probar
brew install nasm pkg-config
.venv/bin/python -B -m herramientas.construir_ffmpeg
.venv/bin/python -B -m herramientas.construir_portable
.venv/bin/python -B -m herramientas.verificar_portable
```

El DMG y su SHA-256 quedan en `dist/`. Se construye un paquete nativo por arquitectura; no se cruzan binarios desde Windows ni se depende de Rosetta para la entrega de Apple Silicon. El empaquetado usa [PyInstaller](https://pyinstaller.org/en/stable/usage.html).

Los errores de inicio se registran en `~/Library/Logs/bisagra/error_inicio.log`. La validación con capturas reales en Mac sigue pendiente.
