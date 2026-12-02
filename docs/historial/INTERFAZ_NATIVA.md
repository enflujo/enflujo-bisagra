# bisagra: interfaz nativa y procesamiento paralelo

Abre **Abrir bisagra.vbs** con doble clic en el Explorador. El acceso utiliza el entorno local ya instalado. La nueva aplicación usa Qt/PySide6 y no necesita navegador ni servidor HTTP. La interfaz web anterior se conserva para no alterar trabajos existentes.

**Revisión y trabajos largos:** ya hay pausa/reanudación, exportación del avance, línea de tiempo por estado y decisiones por cuadro. El fallo de NVENC deja pendiente la comparación y conserva el tracking. El trabajo interrumpido del Escritorio tiene una copia pausada con sus 8.224 medidas. Uso, recuperación y significado de aprobar/conservar/excluir: [REVISION_PAUSA_Y_RECUPERACION.md](REVISION_PAUSA_Y_RECUPERACION.md). Comparación de ideas con los cinco proyectos de referencia: [COMPARACION_REFERENTES.md](COMPARACION_REFERENTES.md).

**Corrección del seguimiento:** las propuestas nuevas incluyen el margen necesario para que una perforación completa no quede cortada por la ventana de búsqueda. La muestra de 96 cuadros con referencia 24 pasó de 42 a 93 aceptados, sin reducir umbrales; quedan tres para revisión. Hay una comparación nueva lista para abrir y pruebas en tramos separados, documentadas en [MEJORA_TRACKING.md](MEJORA_TRACKING.md). Reinicia la app y vuelve a detectar referencias para los nuevos análisis; los trabajos guardados conservan sus estimaciones.

## Prueba sin comandos

1. Selecciona la carpeta de originales y el formato cinematográfico. La app cuenta los archivos y muestra primero/último. Si pegas la ruta, pulsa **Cargar / actualizar secuencia**.
2. Deja marcada **Toda la secuencia** para incluir todos los originales, sin escribir un rango. Para pruebas cortas, desmárcala e indica inicio y cantidad.
3. Usa **Elegir un original limpio…**, o el índice/deslizador y **Ver este fotograma de referencia**, para revisar un cuadro con perforaciones completas. Puede estar en cualquier punto de la bobina. Pulsa **Detectar referencias automáticamente**: fija ese cuadro y comprueba las propuestas en hasta 12 muestras cercanas, no lo sustituye por el cuadro 0.
4. Revisa los recuadros numerados y desmarca los que no pertenezcan al soporte físico. No necesitas dibujar regiones. Si no encuentra referencias fiables, cambia de tramo; no se sustituye la perforación por el movimiento de la escena.
5. Elige destino, tareas simultáneas y velocidad de reproducción. **18 fps es el valor inicial**, no una velocidad universal de Super 8.
6. Pulsa **Analizar y preparar comparación**. La interfaz permanece disponible y muestra progreso. **Detener** conserva los bloques de medidas terminados; una comparación interrumpida no se presenta como terminada.
7. Reproduce el vídeo comparativo, avanza fotograma a fotograma o utiliza **Siguiente problema** y la tabla de segmentos. Los dos lados están codificados en el mismo vídeo y comparten un único reloj.

La ejecución comienza en el bloque del fotograma limpio, visita los bloques hacia el inicio y después hacia el final. Cada imagen se mide contra la **misma referencia fija**; no se encadenan matrices entre imágenes ni se propagan estimaciones rechazadas. Dentro del bloque de referencia se visitan primero el cuadro elegido y sus anteriores, después sus siguientes. Se mantienen como máximo 32 pares de vista por bloque; los bloques de vídeo se unen cronológicamente sin volver a leer los DNG ni repetir la estimación. Las matrices y el vídeo finales conservan el orden original.

Una referencia limpia no garantiza seguimiento de toda la bobina: un cambio de encuadre, un empalme o una perforación ilegible puede requerir otro segmento/calibración. Los fallos permanecen como revisión, nunca se rellenan automáticamente. Las comprobaciones locales al calibrar no certifican los extremos de la bobina.

## Llevar todo el análisis a Fusion

Al terminar, abre **Rotación, recorte y exportación…** y pulsa **Exportar análisis completo a Fusion…**. Guarda un Lua nuevo. Exporta todas las matrices del análisis elegido con una clave por fotograma, sin repetir el análisis. Con **Toda la secuencia** activada al analizar, abarcará todos los originales inventariados.

En Resolve, abre la composición del mismo material y ejecuta en la consola Lua `dofile([[RUTA_COMPLETA_AL_LUA]])`. Sustituye el nodo de prueba por el nuevo `bisagra_…_completa`; no conectes ambos en cadena. La importación no cambia conexiones, medios ni guarda el proyecto. Las claves son posiciones/ángulo de estabilización; el giro y el recorte de entrega de bisagra no están incluidos.

El script verifica carpeta, resolución, píxel cuadrado, cantidad de originales, origen temporal y fps. Requiere la secuencia sin recortar comenzando en tiempo Fusion 0, nombres numéricos consecutivos y la misma resolución en la composición. Si el análisis es una muestra, sus claves quedan en sus ordinales originales, no se desplazan a cero. El informe JSON identifica cada archivo y cualquier cuadro sin corrección.

Por defecto se detiene si falta una matriz válida. Solo **Conservar sin estabilizar (explícito)** exporta esos cuadros con posición neutra y los marca en el informe. No se eliminan cuadros ni se interpola la última corrección válida.

**Estado observado en este equipo:** la carpeta EF_26_00030-EF_26_00031 contiene 19.840 archivos, 00000–19839, pero el MediaIn abierto declara 19.980 cuadros. Antes de importar el análisis completo, vuelve a cargar esa secuencia en Resolve y comprueba que su cantidad sea 19.840. La composición consultada está a 24 fps: elige en bisagra la cadencia que corresponda al material y usa la misma en Resolve; no se cambia automáticamente.

La nueva ruta pasó cuatro pruebas específicas (36 en total), incluido un análisis sintético de 70 imágenes con referencia 35 y salida cronológica verificada. Se ejecutó además una muestra real de 96 cuadros con referencia 24: 42 aceptados y 54 para revisión con el ancla usada en esa prueba; no demuestra una estabilización completa de todos los cuadros. La importación nativa de 48 matrices guardadas se verificó en un nodo temporal desconectado en Resolve 21.2.0.6: error máximo de parámetros inferior a 5×10⁻¹⁶, cinco cuadros neutros por política explícita. Se eliminó ese nodo y se mantuvieron las conexiones existentes. No se analizó automáticamente toda la bobina ni se certificó el render de rotaciones. Evidencia en `results/full_sequence_validation/`.

**Abrir prueba guardada** permite cargar un trabajo terminado. **Abrir análisis en curso o interrumpido…** permite observar los bloques guardados aunque no exista comparación. **Continuar tracking** reanuda trabajos compatibles; **Continuar en una copia…** conserva intacto el trabajo de origen. Reproducir una comparación existente no relee los DNG; inspeccionar un cuadro individual o preparar una comparación pendiente sí requiere leer sus originales.

Hay dos ejemplos ya preparados en `results/desktop_validation_a` y `results/desktop_validation_b`, de 48 fotogramas cada uno.

## Rotación, recorte y exportación

Abre una prueba guardada y pulsa **Rotación, recorte y exportación…**. La nueva ventana permite recortar arrastrando sobre el lienzo, girar, ver dimensiones y zonas sin imagen, guardar ajustes y exportar ProRes 4444, ProRes 422 HQ o H.264 desde los DNG y las matrices originales. Incluye progreso, cancelación, comprobación del codificador y verificación completa del archivo. **Exportar un análisis terminado…** permite reutilizar análisis históricos completos sin vídeo comparativo.

Instrucciones, límites de color/profundidad y evidencia de las muestras cortas: [EXPORTACION_NATIVA.md](EXPORTACION_NATIVA.md). La investigación y las primeras pruebas de Fusion se conservan en [RESOLVE_INTEROPERABILIDAD.md](RESOLVE_INTEROPERABILIDAD.md). La GUI no incorpora comparaciones con exportaciones de Resolve.

## Qué cambió

La interfaz web leía el DNG y preparaba la imagen durante cada avance. Ese trabajo impedía una reproducción regular. La aplicación nativa separa la preparación del vídeo de su reproducción: solo se espera al preparar una muestra; reproducirla no relee DNG, recalcula detecciones ni solicita PNG por HTTP.

El motor conserva la estimación geométrica separada del renderizado. La interfaz crea una previsualización H.264 monocroma de 1440 × 540 en estas capturas, con ambos lados y etiquetas de revisión; no es un máster ni reemplaza los originales. Las matrices de resolución completa y sus diagnósticos permanecen en JSON.

Las referencias automáticas exigen persistencia de forma, ubicación plausible y seguimiento válido en al menos el 75 % de las muestras. Varias referencias deben aportar desplazamientos coherentes. Con menos de tres se usa traslación. Con tres o más se permite evaluar rotación, pero el núcleo exige separación espacial, consenso y mejora del ajuste antes de aplicarla. La recuperación parcial no habilita rotación.

La repetición visual no demuestra por sí sola la naturaleza física de una marca: las propuestas requieren revisión visual. El detector automático de esta versión propone perforaciones; no clasifica automáticamente cualquier borde, texto o marca de todos los formatos. La evidencia real sigue limitada a las digitalizaciones Super 8 disponibles.

## Recursos y mediciones

Equipo detectado: 24 procesadores lógicos y NVIDIA GeForce RTX 3090 con 24 GB. Se comprobó NVENC ejecutando una codificación, no solo buscando el nombre del dispositivo.

- Detección, lectura RAW y estimación: CPU con tareas por fotograma y cola acotada. OpenCV usa un hilo interno por tarea para evitar multiplicar indiscriminadamente los hilos. Predeterminado: ocho tareas en este equipo; configurable.
- Codificación de la comparación: `h264_nvenc` en esta RTX 3090. Si la prueba de NVENC no funciona, se selecciona `libx264` en CPU.
- Reproducción: Qt Multimedia con su backend local. La selección de decodificación acelerada depende de Qt, el controlador y el vídeo; no se afirma que todos los cálculos estén en GPU.
- Las compilaciones actuales de OpenCV informan cero dispositivos CUDA utilizables. No se ha añadido ni validado registro geométrico en CUDA.

Prueba de 24 DNG de EF_26_00032, con igual calibración, lectura, análisis y preparación de imágenes comparativas:

| Tareas | Tiempo |
|---|---:|
| 1 | 4,56 s |
| 4 | 1,56 s |
| 8 | 1,20 s |

Las matrices y decisiones fueron idénticas: mejora de 3,8× en esta prueba. Es una medición corta con posible efecto de caché del sistema, no una garantía sobre todas las unidades o bobinas. Resultados en `results/desktop_parallel_benchmark.json`.

La prueba de reproducción entregó los 48 fotogramas, sin errores, con todos los tiempos de presentación y unos 2,58 s entre el primero y el último. El vídeo tiene 18 fps y duración de 2,67 s. Resultados en `results/desktop_playback_test.json`.

Las muestras automáticas aceptaron 43/48 fotogramas de la primera digitalización y 48/48 de la segunda. Cambian las calibraciones respecto a la regresión histórica: estos números no son una comparación directa con los 320/336 previos ni una certificación visual de todas las correcciones.

La regresión congelada usa las calibraciones anteriores para aislar el cambio de ejecución: conserva 320/336 aceptados, con cero cambios de decisión y cero diferencias de matrices en las 14 ventanas. Su resultado está en `results/desktop_frozen_regression.json`. Las 25 pruebas automatizadas cubren el núcleo anterior, descubrimiento sintético, exclusión de objetos centrales de escena para formatos laterales, cancelación, originales cambiados y equivalencia numérica entre tareas.

## Dependencias y límites

PySide6 6.12.0 está instalado en `.venv`; las versiones se declaran en `requirements-desktop.txt` y el extra `desktop` del proyecto. FFmpeg se localiza en el PATH del equipo. El acceso de doble clic depende de ese entorno local; todavía no es un instalador autónomo para otro computador.

No hay recalibración automática entre segmentos, clasificación aprendida de marcas ni validación real de otros formatos. Estos límites se mantienen visibles para no confundir una aplicación más rápida con un sistema de estabilización ya validado para cualquier material.

Referencias de implementación: [Qt Multimedia](https://doc.qt.io/qtforpython-6.11/PySide6/QtMultimedia/index.html), [QMediaPlayer](https://doc.qt.io/qtforpython-6.8/PySide6/QtMultimedia/QMediaPlayer.html) y [OpenCV CUDA](https://opencv.org/platforms/cuda/).
