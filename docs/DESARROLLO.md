# Trabajar en el código de bisagra

Esta guía explica dónde hacer un cambio, qué contratos conservar y cómo
comprobarlo. La instalación del entorno está en [CONTRIBUTING.md](../CONTRIBUTING.md).

## Empezar por un recorrido concreto

Para entender el programa, sigue un fotograma desde su lectura hasta su entrega:

1. `bisagra/entrada_salida.py` enumera los originales y produce luminancia de
   análisis junto con el mapa a los píxeles originales.
2. `bisagra/perfiles.py` valida la configuración y completa los ajustes.
   `preparacion.py` aplica únicamente cambios de intensidad.
3. `bisagra/detectores.py` calibra y localiza las referencias físicas.
   `referencias_fisicas.py`, `esquinas_recortadas.py` y `contorno_perforacion.py`
   resuelven los casos específicos de bordes y perforaciones recortadas.
4. `bisagra/geometria.py` contrasta las observaciones y calcula una transformación
   actual→referencia. `geometria_local.py` comprueba las partes físicas medidas.
5. `bisagra/proceso.py` ejecuta el recorrido desde la terminal y guarda bloques.
   `bisagra_escritorio/estabilizacion.py` coordina los trabajos recuperables de la
   interfaz, la pausa, la reanudación y las entregas de avance.
6. `bisagra_escritorio/revision.py` aplica las decisiones del operador sobre copias
   de las medidas; `exportacion.py` genera vídeo desde los originales.

El motor no importa Qt ni módulos del escritorio. El escritorio puede importar
el motor. Las herramientas de construcción e investigación quedan fuera de los
paquetes de la aplicación.

## Dónde modificar cada comportamiento

| Cambio | Punto de entrada |
|---|---|
| Nueva lectura de imagen o validación de originales | `bisagra/entrada_salida.py` |
| Parámetros o validación de un perfil | `bisagra/perfiles.py` |
| Calidad o ambigüedad de una localización | `bisagra/detectores.py` |
| Consenso de referencias y transformación | `bisagra/geometria.py`, `geometria_local.py` |
| Detección de propuestas en el escritorio | `bisagra_escritorio/motor.py` |
| Persistencia, pausa y reanudación | `bisagra_escritorio/estabilizacion.py` |
| Composición visual y cambio de etapas | `bisagra_escritorio/interfaz.py` |
| Estado de la sesión y conexión de acciones | `bisagra_escritorio/aplicacion.py` |
| Dibujo y edición de referencias | `bisagra_escritorio/fuente.py` |
| Decisiones de revisión | `bisagra_escritorio/revision.py`, `dialogo_revision.py` |
| Encuadre y generación de vídeo | `bisagra_escritorio/exportacion.py`, `dialogo_exportar_video.py` |
| Archivo `.bisagra` | `bisagra_escritorio/proyecto.py` |
| Vistas reducidas y cachés regenerables | `bisagra_escritorio/previsualizacion.py` |
| Datos para Fusion | `panel_exportar_datos.py`, `puente_resolve.py`, `puente_planar.py` |
| Limpieza de archivos generados | `bisagra_escritorio/almacenamiento.py` |

`Ventana` conserva bastante coordinación de la sesión. Antes de añadir otra
responsabilidad, busca el módulo de dominio de la tabla. Extrae allí el cálculo
o la persistencia y deja en la ventana la lectura de controles y las señales.
Las tareas lentas usan trabajadores; los controles Qt se actualizan en el hilo
principal. Al recibir un resultado asíncrono, comprueba que aún corresponde a la
fuente y al fotograma solicitados.

## Convenciones de lectura y edición

- Escribe en español los nombres propios, comentarios, mensajes y documentación.
  Usa `snake_case` para funciones y variables, `PascalCase` para clases y
  `MAYUSCULAS` para constantes. Los identificadores no necesitan tildes; los textos sí.
- Conserva los nombres que exige una biblioteca: `main` es la entrada declarada
  del paquete; `run`, `paintEvent` o `setUpClass` pueden implementar contratos de
  Qt o de unittest. Los nombres de las API externas y de sus argumentos tampoco
  se traducen.
- Una instrucción por línea. Separa validación, cálculo y escritura con bloques
  claros. Usa retornos tempranos cuando hagan más sencillo seguir el recorrido.
- Documenta el contrato junto a la función con una docstring. Una operación
  sencilla necesita una frase; una operación con archivos, coordenadas o estados
  necesita entradas, resultado, unidades, efectos y errores relevantes.
- Explica por qué existe una restricción o una decisión del algoritmo. Evita
  comentarios que solo repitan la siguiente instrucción y documentación generada
  mecánicamente a partir del nombre de la función.
- Añade tipos cuando aclaren el contrato. Evita `Any`, conversiones o clases
  auxiliares que solo hagan más largo el mismo recorrido. En operaciones NumPy,
  documenta también forma, orden de coordenadas y unidades.
- Captura errores que puedas interpretar o resolver en ese nivel. Conserva el
  motivo al enviar un cuadro a revisión; no conviertas un fallo en un éxito vacío.

## Coordenadas y medidas

Las dimensiones de una imagen se expresan como **(alto, ancho)**. Los puntos y
desplazamientos se expresan como **(x, y)**. Una zona normalizada usa
`[x0, y0, x1, y1]`; una caja en píxeles usa `[x, y, ancho, alto]`.

Las matrices del motor son homogéneas de 3×3 y multiplican vectores columna:
`p_referencia = M @ p_actual`. Las coordenadas corresponden a centros de píxel.
`analysis_to_original` incluye el desfase del centro al reducir la imagen;
escalar únicamente la traslación pierde esa información. La matriz
`matrix_source_to_reference_original` es la que se aplica a los originales.
PlanarTransform usa otra serialización, encapsulada en su módulo de intercambio.

Una observación válida no equivale por sí sola a una transformación aceptada.
El ajuste necesita evidencia física suficiente. Un borde observa su normal;
una esquina ausente no se reconstruye desde el formato nominal de película.
El movimiento de la escena se conserva como diagnóstico y no dirige la corrección.

## Archivos y estados

Los nombres de archivo y las claves JSON existentes son contratos de datos:
se conservan aunque estén en inglés. No hagas una traducción mediante reemplazo
global de cadenas. Las funciones Python que los leen y escriben usan nombres
en español; una modificación del formato necesita diseño y validación propios.

| Archivo | Responsabilidad |
|---|---|
| `.bisagra` | Configuración, vínculo local y copia incorporada de medidas, revisiones, calibración y ajustes; huellas SHA-256 de originales, sin incluir las fotos |
| `calibration.json`, `templates.npz` | Referencia física, perfil, plantillas y huellas |
| `run.json` | Fuentes, selección, calibración e identidad del análisis |
| `batch_*.json` | Bloques de medidas confirmados |
| `progress.json` | Resumen regenerable del avance |
| `segments.json` | Intervalos y eventos de diagnóstico |
| `review_decisions.json` | Historial de decisiones del escritorio separado de las estimaciones |

El análisis por terminal y el escritorio tienen coordinadores distintos.
El escritorio suele guardar el análisis dentro de `trabajo/analysis/` y añade
control de escritura, ejecución paralela y estados recuperables. Los contratos
de cada función indican qué ruta espera; no infieras que toda carpeta es un trabajo.

Las escrituras JSON pasan por un temporal y un reemplazo. La coordinación de
escritorio mantiene un único escritor con `bloqueo_escritura`. La exportación
comprueba la identidad del original incluso cuando existen vistas en caché.
Las funciones de limpieza verifican enlaces y solapamientos antes de borrar.

**La firma del motor incluye bytes de código.** Cambiar formato, nombres o
docstrings también cambia la identidad del análisis. Un trabajo anterior puede
abrirse para consulta, pero reanudar su estimación con otro motor exige un análisis
nuevo. Conserva esa comprobación: una limpieza de estilo no justifica mezclar
medidas de ejecuciones con firmas diferentes.

## Formato y comprobaciones

Ruff tiene una versión fijada en el extra `desarrollo`. `pyproject.toml` define
Python 3.14, cuatro espacios, comillas dobles, finales LF y una longitud objetivo
de 100 caracteres. Los textos indivisibles pueden superar esa longitud.
`.editorconfig` comparte las convenciones básicas con el editor.

La inspección también exige documentación en los módulos y en las clases y
funciones públicas del motor y del escritorio. Las clases de prueba y las
funciones de herramientas y experimentos quedan fuera de esa exigencia de API;
sus módulos sí deben explicar su propósito.

```powershell
# Comprobar sin modificar archivos.
.\.venv\Scripts\python.exe -B -m herramientas.calidad

# Aplicar formato y correcciones seguras; después comprobar.
.\.venv\Scripts\python.exe -B -m herramientas.calidad --corregir

# Comprobar el comportamiento con preferencias aisladas y Qt sin pantalla.
.\.venv\Scripts\python.exe -B -m herramientas.probar
```

También puedes ejecutar `python -m ruff check .` y
`python -m ruff format --check .` por separado con el intérprete del entorno.
Si usas una extensión de Ruff en el editor, selecciona ese entorno y la
configuración del repositorio. No requiere configurar otro formateador.

El flujo de pull requests y la comprobación previa a publicar ejecutan estilo,
formato y pruebas. Una prueba debe cubrir comportamiento observable: geometría,
persistencia, decisiones o protección de originales. Los cambios de formato y
documentación se verifican con estas comprobaciones y la suite existente.

Las pruebas de Fusion usan simulaciones Lua cuando el intérprete está disponible.
Esas simulaciones no certifican la integración con una instalación de Resolve;
los ensayos nativos y su alcance se explican en la documentación de publicación.
