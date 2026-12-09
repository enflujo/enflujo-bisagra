# Contribuir

Esta primera versión pública busca capturas variadas, informes reproducibles y mejoras pequeñas que se puedan comprobar. Usa las plantillas de Issues para errores, propuestas y resultados de pruebas. Mantén una conversación respetuosa y describe lo observado sin descalificaciones.

## Preparar el desarrollo

Desde la raíz del repositorio, con Python 3.14 de 64 bits:

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[escritorio,desarrollo]"
.\.venv\Scripts\python.exe -B -m herramientas.probar
```

El corredor descubre `tests/test_*.py`, usa Qt sin pantalla y aísla las preferencias en una carpeta temporal para no modificar los proyectos recientes del usuario. Mantiene una sola aplicación Qt y normaliza las rutas temporales de cada sistema. Imprime el nombre de cada prueba y las trazas de los fallos en el momento; `results/publicacion/pruebas.json` conserva también el estado parcial y la prueba en curso si una biblioteca nativa termina el proceso. Algunas pruebas requieren FFmpeg/ffprobe o el intérprete de Fusion; se omiten si no están disponibles. Las pruebas comunes generan imágenes sintéticas, sin necesitar tus películas.

Para ejecutar un módulo específico:

```powershell
.\.venv\Scripts\python.exe -B -m herramientas.probar test_almacenamiento
```

En Mac, crea el entorno con `python3.14 -m venv .venv` y usa `.venv/bin/python` en lugar de `.venv\Scripts\python.exe`. La construcción nativa y los artefactos de Actions se explican en [MACOS.md](docs/MACOS.md).

## Cambios y revisión

La [guía de desarrollo](docs/DESARROLLO.md) explica los módulos, el recorrido de
un fotograma, las coordenadas y los contratos de persistencia. Úsala para ubicar
el cambio antes de editar.

El formato y las importaciones se comprueban con Ruff, instalado con el extra
`desarrollo` y configurado en `pyproject.toml`:

```powershell
.\.venv\Scripts\python.exe -B -m herramientas.calidad --corregir
.\.venv\Scripts\python.exe -B -m herramientas.calidad
```

La primera orden aplica formato y arreglos seguros; la segunda solo comprueba.
Las pull requests también ejecutan estas comprobaciones antes de las pruebas.
Documenta las funciones con su propósito y, cuando corresponda, sus entradas,
resultados, unidades, efectos sobre archivos y errores esperados. Los comentarios
explican decisiones que el código por sí solo no permite entender.

- Explica el problema, los pasos para reproducirlo y el comportamiento resultante.
- Añade una prueba cuando corrijas un fallo del motor, persistencia, integridad de datos o eliminación de archivos. Para textos y cambios menores de presentación, basta una comprobación pertinente.
- No incluyas originales, exportaciones de películas, proyectos personales, cachés, entornos virtuales ni credenciales.
- Usa español para nuevos textos e identificadores propios. Conserva las claves históricas y los identificadores externos cuando sean parte de un formato interoperable.
- Las medidas aceptadas deben tener evidencia física verificable. No conviertas silenciosamente cuadros inciertos en aprobados.
- El motor guarda firmas para impedir mezclar estimaciones de versiones distintas. Un cambio de algoritmo puede exigir un análisis nuevo; no elimines esa comprobación para hacer pasar una prueba.
- Declara la procedencia y licencia de cualquier recurso o código externo que propongas incorporar.

Los scripts en `herramientas/investigacion/` y los informes en `docs/historial/` son antecedentes. Algunos esperan resultados locales no distribuidos y no forman parte de la instalación ni de la guía vigente. Los comandos de esa carpeta se ejecutan como módulos desde la raíz, por ejemplo `python -m herramientas.investigacion.inspeccionar_capturas`.

La versión del paquete público está en `pyproject.toml` y el motor declara la misma versión en `bisagra/__init__.py`. El formato de proyecto es únicamente `.bisagra`; no se mantienen alias de los nombres anteriores ni adaptadores de sus proyectos o firmas.

## Preparar artefactos

```powershell
.\.venv\Scripts\python.exe -m build
.\.venv\Scripts\python.exe -m twine check dist/*.whl dist/*.tar.gz
.\.venv\Scripts\python.exe -m herramientas.preparar_publicacion
```

Consulta [la guía de publicación](docs/PUBLICACION.md) antes de crear una Release. Estas órdenes generan archivos locales; no suben contenido a GitHub ni a PyPI.

En GitHub, cada pull request ejecuta **Pruebas**, con la suite completa en Windows. Un push a `main` ejecuta **Publicar version**: repite esa comprobación, incrementa la versión, genera las notas desde los mensajes de commit y publica las tres aplicaciones verificadas. La suite completa no se repite en cada Mac; cada binario conserva su prueba de interfaz, análisis, guardado y reanudación.

El incremento predeterminado es `patch`. El último commit del push puede incluir `[minor]`, `[major]` o `[skip release]`. Escribe títulos descriptivos en español, porque aparecerán en el historial público. Antes de un nuevo push, integra el commit de versión del bot con `git pull --ff-only`. No edites a mano la versión para el flujo automático. Consulta [PUBLICACION.md](docs/PUBLICACION.md) para reintentos y construcciones manuales sin publicación.
