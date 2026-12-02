# bisagra 0.3

bisagra es el núcleo general de estabilización del proyecto. Sus entradas son una secuencia, un perfil de formato/captura y una calibración. No contiene nombres de estas películas, rutas de sus originales ni dimensiones de perforación de Super 8 como constantes universales.

La implementación actual ya permite trabajar por lotes, retomar análisis, guardar transformaciones, revisar fallos y renderizar por separado. Sigue siendo una versión experimental: los formatos distintos de Super 8 tienen pruebas sintéticas y estructura configurable, pero necesitan validación con digitalizaciones reales antes de considerarse soportados para producción.

## Qué está implementado

| Componente | Comportamiento |
|---|---|
| Lectura | DNG Bayer mediante muestras verdes; PNG, TIFF y JPEG enteros mediante lectores independientes. Inspección antes de calibrar. Los originales se abren para lectura. |
| Perfiles | Identidad de 8 mm, Super 8, 9,5 mm, 16 mm, 35 mm o formato personalizado. Geometría y escala de captura separadas. |
| Parámetros físicos | Campos para tamaño de perforación, paso, perforaciones/fotograma y fuente documental. Si se aportan tamaño y píxeles/mm, la calibración comprueba el tamaño observado. No se rellenan dimensiones desconocidas por suposición. |
| Calibración | Varias ROI independientes; detección por cuatro umbrales, forma y persistencia. Rechaza referencias incompletas o ambiguas. Admite polaridad clara u oscura. |
| Seguimiento | Plantillas de bordes, distinción entre el mejor y segundo pico, refinamiento ECC de intensidad y comprobación de ida/vuelta. Rechaza regiones planas, coincidencias ambiguas y búsquedas contra el límite. |
| Perforaciones parciales | Si falla la plantilla completa, busca al menos dos esquinas separadas con desplazamiento coherente. Rechaza empates y una sola esquina; estas recuperaciones no habilitan rotación. |
| Otras referencias | Bordes físicos verificados con medición de un solo eje; parches físicos con textura bidimensional. Los bordes pueden verificar una traslación o resolverla si hay dos ejes independientes. |
| Geometría | Traslación por consenso robusto. Rotación opcional únicamente con tres o más referencias, separación espacial suficiente y mejora medible del ajuste. Reajuste rígido sin introducir escala. |
| Contenido | Correlación de fase como diagnóstico. No se usa para borrar movimiento cinematográfico. |
| Tiempo | Aviso de saltos grandes. No suaviza automáticamente la trayectoria ni interpola errores de detección. |
| Segmentación | Intervalos y eventos por pérdida persistente, recuperación, cambio de dimensiones o salto persistente. Conserva la referencia y propone revisión; no recalibra silenciosamente. |
| Persistencia | JSON por bloques de 32 imágenes, escritura atómica, progreso y reanudación. Comprueba configuración, inventario, código y versiones de dependencias. |
| Revisión | Causas de rechazo, hojas de contacto y decisiones manuales en un archivo separado con historial y motivo. |
| Renderizado | Previsualización o PNG/TIFF de 16 bits elegidos explícitamente. Una transformación geométrica por imagen; conserva la resolución de referencia. |
| Lotes | Lista de trabajos con calibraciones y rangos independientes para distintas películas o segmentos. |

La decisión `accepted` significa que se cumplieron los controles configurados, **no que el error verdadero sea conocido**. Las puntuaciones son heurísticas, no probabilidades calibradas.

## Diseño a partir de aplicaciones existentes

La investigación de código está documentada con revisiones y licencias en [el informe inicial](INFORME_INICIAL.md). Se adoptaron estas ideas mediante una implementación propia:

- **AfterScan:** calibración y búsqueda de plantillas específicas del material, con medidas de calidad. Se separan de la interfaz y del formato de exportación.
- **PerfPan:** referencia física, rechazo de situaciones ambiguas y registro de decisiones revisables.
- **Stabilo:** exclusión de regiones y ajuste robusto de correspondencias. Su uso potencial de contenido queda subordinado a evidencia física; no se reutiliza silenciosamente una matriz anterior si falla una observación.
- **vid.stab:** separación entre análisis y aplicación de transformaciones, con resultados persistentes.
- **Super8FilmScanner:** contornos y geometría para calibrar. Se evita devolver coordenadas ficticias cuando falta una perforación.

No se incorporó código de esos repositorios. Las funciones numéricas de correlación, ECC y ajuste robusto se delegan a OpenCV; RAW se delega a LibRaw mediante rawpy.

## Uso

Ejecutar desde la carpeta `estabilizacion`, usando el entorno virtual existente. Todas las rutas siguientes son ejemplos explícitos; cada trabajo puede apuntar a otra secuencia.

### Interfaz de escritorio

Abre `Abrir bisagra.vbs` o ejecuta `.\.venv\Scripts\python.exe -m bisagra_escritorio.aplicacion` desde la raíz del proyecto. La interfaz web del prototipo fue retirada. La guía vigente de navegación, proyectos y exportación está en [README.md](README.md).

Los apartados siguientes documentan la línea de órdenes histórica de la versión 0.3, anterior al cambio de nombre del paquete a `bisagra`.

### 1. Inspeccionar

```powershell
.\.venv\Scripts\python.exe -m bisagra inspect 'E:\__digitalizadora__\EF_26_00030-EF_26_00031'
```

El inventario incluye imágenes soportadas en esa carpeta, sin recorrer subdirectorios. Si una carpeta contiene varias secuencias o derivados, separarlas mediante una entrada claramente delimitada antes de procesar. El muestreo de metadatos no certifica que todos los archivos sean idénticos; cada imagen se comprueba durante el análisis.

### 2. Crear el perfil de captura

```powershell
.\.venv\Scripts\python.exe -m bisagra profile `
  --format super8 `
  --roi '0,0.05,0.23,0.95' `
  --output mi_captura.json
```

Una ROI es `[izquierda, arriba, derecha, abajo]`, entre 0 y 1. Este ejemplo corresponde al margen izquierdo de las capturas actuales, **no a una regla general de Super 8**.

Repetir `--roi` para varias referencias, cada una con una sola perforación completa en el fotograma de calibración. Para 9,5 mm ubicar las ROI donde aparezcan las perforaciones centrales; para 16 o 35 mm configurar los lados realmente visibles y las perforaciones apropiadas. La orientación de captura puede variar: no se deduce únicamente del nombre del formato.

El archivo JSON admite por ancla `"polarity": "dark"` para una representación invertida. Para comprobar dimensiones físicas se pueden completar `physical.perforation_mm`, `physical.source`, `capture.pixels_per_mm` y `capture.film_axis`. El paso y las perforaciones por fotograma se conservan como descripción del formato; todavía no generan automáticamente una retícula de búsqueda.

Por defecto se aplica traslación. `--model rigid-auto` permite evaluar rotación, pero no elimina los requisitos de tres referencias, separación, consenso, error y escala. Con una referencia el resultado siempre sigue siendo traslacional.

### Referencias adicionales y recuperación parcial

El campo `anchors` del perfil admite estos tipos, además de `perforation`:

```json
[
  {"id":"borde_pelicula", "kind":"film_edge", "physical_verified":true,
   "normal_axis":"x", "roi":[0.02,0.2,0.2,0.8]},
  {"id":"marca_fisica", "kind":"physical_patch", "physical_verified":true,
   "roi":[0.1,0.1,0.6,0.8], "template_roi":[0.25,0.3,0.36,0.45]}
]
```

Son coordenadas ilustrativas, no una calibración de tus películas. `physical_verified` declara que se ha comprobado que la referencia se mueve con el soporte: una ventanilla fija del escáner o una línea de la escena no sirven. Un borde vertical observa X; uno horizontal observa Y. Dos bordes paralelos no resuelven el eje restante. Los bordes unidimensionales no validan rotaciones y el resultado lo indica explícitamente. Un parche debe conservar su apariencia física entre los fotogramas analizados; una marca que desaparece no es referencia permanente de toda la bobina.

La calibración de una perforación sigue requiriendo una referencia completa. Durante el seguimiento, `partial_enabled` activa la recuperación de esquinas, con `partial_score_min` y `partial_consensus_px` más exigentes que la plantilla completa. El centro se reconstruye desde la geometría calibrada, nunca desde el rectángulo visible recortado. Dos grupos igualmente plausibles se rechazan. Cada resultado conserva las esquinas utilizadas, las alternativas y el motivo de fallo de la plantilla completa.

### 3. Calibrar

```powershell
.\.venv\Scripts\python.exe -m bisagra calibrate `
  --reference 'E:\__digitalizadora__\EF_26_00030-EF_26_00031\00000.dng' `
  --profile mi_captura.json `
  --output trabajo\calibracion
```

El directorio debe ser nuevo. Se guardan plantillas, metadatos, hashes y `anchors.png` para revisar qué referencias se seleccionaron. Si una ROI contiene varias perforaciones, reducirla o dividirla en anclas separadas. Una calibración se reutiliza dentro de la geometría de captura que representa; un cambio real de encuadre requiere otra.

### 4. Estimar sin renderizar

```powershell
.\.venv\Scripts\python.exe -m bisagra analyze `
  'E:\__digitalizadora__\EF_26_00030-EF_26_00031' `
  --calibration trabajo\calibracion `
  --output trabajo\analisis `
  --start 0 --count 300
```

`--start` es un índice de la lista de archivos ordenada naturalmente, no necesariamente el número del nombre. `--count` limita imágenes seleccionadas; `--step` permite un muestreo espaciado. Omitir `--count` procesa hasta el final. Empezar con una muestra y revisar su calibración antes de lanzar una bobina completa.

Repetir el mismo comando con `--resume` retoma los bloques completos. Una interrupción dentro de un bloque vuelve a calcular como máximo 32 imágenes. Si cambia el inventario, el código o los parámetros, el programa exige un resultado nuevo. Los bloques completos no se editan para mezclar otra ejecución.

Las matrices se guardan como **origen → referencia, coordenadas completas de la imagen, X derecha e Y abajo**. La conversión desde análisis incluye escala y posición de centros de píxel, también para rotación. `matrix_source_to_reference_original: null` significa que no existe una corrección aceptada.

### 5. Revisar

```powershell
.\.venv\Scripts\python.exe -m bisagra report trabajo\analisis --output trabajo\revision
```

Produce `summary.json` y una hoja de contacto. Los avisos de saltos no se convierten por sí solos en rechazos: un salto de transporte real puede requerir una corrección grande. Los cambios fuera de los límites del perfil sí se rechazan.

El análisis genera también `segments.json`; el informe incluye esos intervalos. Se pueden recalcular sobre un análisis existente:

```powershell
.\.venv\Scripts\python.exe -m bisagra segment trabajo\analisis
```

Por defecto, tres fallos consecutivos abren un intervalo de revisión y tres desplazamientos alejados de la referencia temporal estable señalan un cambio persistente (`segment_failure_run`, `segment_jump_run`). Un cambio de dimensiones lo señala inmediatamente. Los eventos registran el inicio estimado y el fotograma donde se confirmó; con muestreo espaciado su resolución queda limitada por `--step`. La recuperación vuelve a usar la misma calibración. La detección no identifica semánticamente un empalme ni calcula automáticamente una nueva orientación o escala: propone revisar esos intervalos y, si corresponde, crear otra calibración y trabajo por lote.

Una decisión manual explícita puede añadirse sin alterar las medidas originales:

```powershell
.\.venv\Scripts\python.exe -m bisagra override trabajo\analisis `
  --frame '00042.dng' --dx 12.5 --dy -8.0 `
  --reason 'Medición manual revisada contra la referencia del trabajo' `
  --output trabajo\decisiones.json
```

`dx` y `dy` son la transformación absoluta hacia la referencia, en píxeles originales; no son un incremento sobre la estimación previa. El nombre debe existir en ese trabajo. Cada decisión añade una entrada al historial. Estos valores son un ejemplo de sintaxis, no correcciones propuestas para el fotograma 00042.

### 6. Renderizar explícitamente

```powershell
.\.venv\Scripts\python.exe -m bisagra render trabajo\analisis `
  --format preview --limit 30 --output trabajo\previsualizacion
```

Para probar una salida de alta profundidad, elegir `--format png16` o `--format tiff16`; se puede añadir `--overrides trabajo\decisiones.json`. Los cuadros rechazados se omiten en esas salidas y aparecen en el manifiesto. La previsualización los muestra sin corrección y los marca para revisión.

**Todavía no es un renderizador máster con gestión de color completa.** El adaptador DNG usa revelado lineal a primarias sRGB, balance de cámara y 16 bits. No incrusta ICC ni conserva el mosaico RAW en la imagen transformada. TIFF/PNG son opciones de prueba, no una imposición para Resolve. JPEG y entradas de 8 bits no recuperan precisión al guardarse en 16 bits. Los DNG originales permanecen como fuente de máxima flexibilidad.

### 7. Procesar trabajos o segmentos

```json
{
  "jobs": [
    {
      "source": "E:/mi_secuencia",
      "calibration": "trabajo/calibracion_segmento_1",
      "output": "trabajo/segmento_1",
      "start": 0,
      "count": 500
    },
    {
      "source": "E:/mi_secuencia",
      "calibration": "trabajo/calibracion_segmento_2",
      "output": "trabajo/segmento_2",
      "start": 500,
      "count": 500
    }
  ]
}
```

```powershell
.\.venv\Scripts\python.exe -m bisagra batch trabajos.json
```

Las rutas relativas se resuelven desde el directorio de ejecución. Los segmentos tienen referencias independientes: para unir sus salidas sin saltos de encuadre hace falta definir un lienzo común o revisar el encuadre de cada segmento. No se concatenan matrices como si todas compartieran una referencia global.

## Pruebas y resultados de esta versión

Hay 21 pruebas automatizadas en el conjunto del proyecto. Comprueban geometrías sintéticas diferentes, polaridad invertida, cambios de exposición, daño local, ambigüedad, ausencia de referencia, consenso con valores anómalos, rotación recuperable y prohibida, coordenadas, reanudación, fuentes intactas, revisión manual y salida de 16 bits. Las nuevas pruebas cubren perforaciones recortadas, falsas esquinas creadas por obstrucciones, bordes con uno o dos ejes observables, parches físicos y segmentación. Una integración verifica pérdida y recuperación a través del límite entre bloques y después de reanudar. Otra detecta varias perforaciones rotadas mientras el contenido interior cambia independientemente.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -p 'test_*.py' -v
```

La regresión real usa los mismos 336 fotogramas de las 14 ventanas anteriores, calibrando una referencia por digitalización. La versión 0.3 acepta **320/336 (95,24 %)**, con **16 para revisión**, frente a 314/336 de 0.2 y 267/336 del experimento inicial. Las 314 transformaciones antes aceptadas permanecen idénticas. La regresión queda en `results/bisagra_v03_release/benchmark_summary.json` y la comparación por fotograma en `comparison_v02.json`. No se añadieron excepciones por película o número de fotograma al motor. Las referencias adicionales se validan con pruebas sintéticas; no se han declarado bordes de los materiales reales como referencias físicas sin verificarlos.

Las seis recuperaciones nuevas pertenecen a EF_26_00032: 00000, 00002, 00009, 00011, 00019 y 21686. La revisión visual de `partial_recovery_review.jpg` confirma que las regiones utilizadas corresponden a las perforaciones: cinco cerca del límite izquierdo y una con daño en la parte inferior. Esta comprobación no mide el error subpíxel ni demuestra estabilidad perfecta. El algoritmo conserva la traslación y no estima rotación a partir de estas recuperaciones.

La segmentación identifica pérdida de referencia desde 21682, recuperación en 21685–21686 y nueva pérdida desde 21687. También señala cambios persistentes de posición en 00009 y 00020 de la primera ventana: son avisos heurísticos de registro, no empalmes confirmados. La regresión está formada por ventanas separadas; no permite inferir lo sucedido en los intervalos no analizados.

En los subconjuntos donde el detector anterior puede medir el centro, la dispersión de ese centro después de la transformación está aproximadamente entre 0,26 y 1,23 píxeles originales según el tramo. Es una medida de consistencia de la misma perforación, no una verdad independiente. La cobertura mejoró especialmente en material claro; algunos casos junto al límite de imagen se rechazan ahora de forma más conservadora.

Los cuadros nuevos aceptados necesitan validación independiente. Las hojas de revisión de material claro y cambio de geometría permitieron verificar visualmente la ubicación de las referencias muestreadas; no certifican todos los fotogramas ni otros formatos.

El ejecutable de regresión `medir_rendimiento.py` mantiene las rutas y ventanas de prueba fuera del motor. Los JSON incluyen la huella de código y configuración, comprobada contra el código entregado. La ejecución actual usa `medir_rendimiento.py --runs-dir bisagra_v03_release`. Los resultados de 0.2 permanecen en `results/bisagra_v02_release/` para comparación.

## Desarrollo pendiente para una herramienta de producción

1. **Conjunto de validación real de varios formatos.** Incluir 8, 9,5, 16 y 35 mm, materiales claros/oscuros, encogimiento, empalmes y configuraciones distintas. Anotar referencias independientes y reservar pruebas que no se usen para ajustar el algoritmo.
2. **Ampliar las observaciones físicas.** Validar los nuevos bordes y perforaciones parciales en más materiales; incorporar retículas y múltiples plantillas por estado del material.
3. **Recalibración entre segmentos.** Clasificar cambios de orientación/escala y empalmes, revisar nuevas calibraciones y mantener un lienzo común. La segmentación actual detecta anomalías de registro, pero no resuelve automáticamente la geometría del segmento siguiente.
4. **Validación temporal calibrada.** Estimar incertidumbre real, evaluar conservación del movimiento cinematográfico y establecer criterios de error/cobertura sobre todos los métodos comparados.
5. **Renderizado de producción.** Integrar el revelado y espacio de trabajo acordados con Resolve, máscaras válidas y recorte, metadatos, exportación de secuencias o vídeo y verificación de profundidad efectiva.
6. **Interfaz de revisión.** Mostrar alternativas y permitir corregir anclas, segmentos y transformaciones sobre los mismos archivos auditables.

No se ha entrenado un modelo aprendido ni se ha añadido deformación local, perspectiva o corrección de escala. Se incorporarán únicamente si una comparación controlada demuestra que resuelven errores físicos reales y no dañan el movimiento o la geometría original.
