# Preparar una publicación

Las publicaciones automáticas ofrecen un ZIP portátil de Windows y un DMG para cada arquitectura de Mac. El ZIP de fuentes es una descarga aparte para desarrollo. Consulta [PORTABLE_WINDOWS.md](PORTABLE_WINDOWS.md) y [MACOS.md](MACOS.md) para el contenido y la verificación de cada aplicación.

## Publicar con un push

Una vez subidos los workflows a `main`, cada push a esa rama ejecuta **Publicar version**. No hace falta crear etiquetas, editar las versiones a mano ni descargar y volver a subir artefactos.

| Último mensaje de commit del push | Resultado, tomando 0.1.0 como ejemplo |
|---|---|
| `Corrige el recorte al exportar` | `0.1.1` (corrección predeterminada) |
| `[minor] Agrega una opción de revisión` | `0.2.0` |
| `[major] Cambia el formato de proyecto` | `1.0.0` |
| `[skip release] Ajusta una nota interna` | Ejecuta pruebas, sin nueva versión ni construcción |

El workflow realiza estos pasos:

1. Ejecuta la suite completa en Windows. Las pull requests ejecutan esa comprobación sin publicar.
2. Calcula la siguiente versión a partir de la del código y las etiquetas alcanzables de `main`. Actualiza `pyproject.toml`, `bisagra/__init__.py`, README y CHANGELOG.
3. Guarda un commit del bot y la etiqueta `v…` en una sola operación de Git, sin forzar el historial. Si `main` avanzó antes de preparar la versión, omite la ejecución antigua.
4. Construye Windows, Mac Apple Silicon y Mac Intel desde ese mismo commit. En cada paquete comprueba interfaz, análisis, guardado, reanudación y firma del motor. La suite completa no se repite en cada Mac.
5. Después de que pasen los tres trabajos, descarga sus artefactos y comprueba las huellas SHA-256. Crea un borrador de Release, carga los tres paquetes, sus huellas, las fuentes y `SHA256SUMS.txt`, y finalmente lo publica.

El título será **Bisagra X.Y.Z — experimental** mientras el primer número sea cero. Las notas incluyen una tabla con enlaces directos para Windows, Mac Apple Silicon e Intel, instrucciones de apertura y los cambios desde la etiqueta anterior. Las notas se extraen de los títulos de tus commits: escribe qué cambió para la persona que usa la aplicación. Las versiones 1.x se publican sin la marca experimental.

## Seguir trabajando y reintentar

El bot añade un commit a `main`. Antes de seguir trabajando, pulsa **Pull** en tu cliente de Git o ejecuta:

```sh
git pull --ff-only
```

Los commits y etiquetas del bot usan el `GITHUB_TOKEN` de la ejecución y no disparan otro ciclo de publicación. El flujo llama directamente a los workflows reutilizables de pruebas y construcción; no requiere un token personal. Este comportamiento está documentado por [GitHub](https://docs.github.com/en/actions/concepts/security/github_token).

Si una construcción falla, la versión y la etiqueta pueden estar preparadas, pero la Release no se hace pública. Abre la ejecución en Actions y usa **Re-run failed jobs** después de resolver el problema. Si repites toda la misma ejecución, reutiliza su versión en lugar de incrementarla otra vez. Una carga interrumpida deja un borrador recuperable. Una Release ya publicada no se sobrescribe al reintentar.

Si necesitas cambiar código para resolver el error, haz otro commit y push: creará otra versión. El historial de código puede contener versiones preparadas sin descarga; **Releases** es la referencia de versiones efectivamente publicadas. Las publicaciones se serializan para que no compitan por la misma versión; si llegan varios pushes mientras hay uno en curso, GitHub conserva el más reciente en espera.

También puedes usar **Actions → Publicar version → Run workflow**, seleccionando `main`, para iniciar una publicación y elegir el incremento manualmente. En otras ramas no se publica.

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

## Construir sin publicar

Usa **Actions → Construir descargables → Run workflow** y elige un sistema o todos. La suite completa es opcional en el formulario; la verificación de cada paquete es obligatoria. Los archivos quedan en Artifacts. Este workflow por sí solo no crea ni edita Releases.

Las etiquetas creadas manualmente conservan la construcción con pruebas completas en cada sistema y deben coincidir con `pyproject.toml`. Para las publicaciones normales usa el push a `main` y deja que el bot gestione las etiquetas.

La validación local de los workflows no equivale a haber ejecutado CI. Al activar esta automatización por primera vez, comprueba la ejecución real de **Publicar version**. La primera versión automática incrementa la versión vigente; no reemplaza la Release de prueba creada anteriormente.

## Lo que sigue pendiente de la comunidad

- Pruebas de instalación e interacción en otros computadores y capturas.
- Confirmar comportamiento en macOS/Linux antes de anunciarlos como plataformas soportadas.
- Validación de bobinas largas, RAW y referencias difíciles con ejemplos reproducibles.
- Comprobaciones gráficas de Fusion en cada edición y versión que se quiera declarar compatible.
- Un instalador autónomo, si se decide ofrecerlo, con su distribución y avisos de dependencias revisados.
