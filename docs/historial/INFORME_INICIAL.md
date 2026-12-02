# Inspección y primeras pruebas de estabilización Gugusse

Fecha: 9 de noviembre de 2026.

Actualización posterior: se recibió `D:\EF_26_00030-31.mov` y se completó una comparación angular sobre cinco tramos. Véase [Comparación con Resolve](COMPARACION_RESOLVE.md). Las cifras siguientes corresponden a la primera ronda de pruebas.

Las capturas permiten estimar directamente el desplazamiento de la película desde los DNG, sin TIFF intermedios. El registro por perforación produce resultados iniciales útiles, pero falla en materiales claros, discontinuidades y cambios de encuadre. La prioridad es mejorar y validar la detección física antes de incorporar correcciones basadas en contenido. **Todavía no se puede afirmar que el prototipo supere al Planar Tracker de Resolve.**

## Material inspeccionado

| Secuencia | Archivos | Numeración | Tamaño decimal |
|---|---:|---|---:|
| EF_26_00030-EF_26_00031 | 19.840 DNG | 00000–19839 | 366,963 GB |
| EF_26_00032 | 21.698 DNG | 00000–21697 | 401,328 GB |

Ambas carpetas son planas, sin otros formatos ni huecos en la numeración. La primera tiene archivos de 18.496.096 bytes. La segunda incluye 17 de 18.496.092 bytes y 21.681 de 18.496.096 bytes; esa diferencia de cuatro bytes no se trató como corrupción ni como evidencia de otra resolución.

Se inventariaron todos los nombres y tamaños. Los metadatos detallados se leyeron en **24 muestras uniformemente distribuidas por secuencia**, incluidos ambos extremos; no en los 41.538 encabezados. Todas esas muestras presentan:

- 4056 × 3040, un canal CFA Bayer BGGR, 12 bits por muestra, sin compresión.
- Cámara RaspberryPi, modelo imx477; software PiDNG; DNG 1.4.
- BlackLevel 256, WhiteLevel 4095; orientación TOPLEFT.
- ExposureTime 1/30, ISO 100 y el mismo AsShotNeutral en las muestras. Son valores declarados en metadatos, no una medición independiente de la exposición real.

El DNG contiene datos del sensor y matrices de color; no debe describirse como una imagen sRGB ya revelada. La matriz RAW se decodifica en un contenedor `uint16`, aunque la captura declara 12 bits. Las previsualizaciones son monocromas porque promedian las dos posiciones verdes del mosaico; su aspecto no demuestra que la película original sea monocroma.

Las hojas `results/<secuencia>/contact_sheet.jpg` muestran la imagen completa sin recortar. Hay una perforación lateral, margen de película y fragmentos de fotogramas vecinos en muchas capturas. No se ha validado que todas las líneas visibles sean bordes físicos de la película: algunas pertenecen a la ventanilla o a la imagen expuesta.

## Observaciones del material

La geometría difiere entre secuencias. En el primer fotograma, el centro de la perforación se estima aproximadamente en (473, 1411) píxeles originales para la primera y (272, 1561) para la segunda. Son resultados del detector, no dimensiones físicas calibradas. En la segunda secuencia queda menos margen a la izquierda.

Se observan escenas con personas, desplazamientos y cambios de encuadre; no conviene atribuir todo su movimiento a la digitalizadora. También aparecen rayas y manchas. La suciedad o marcas persistentes podrían proceder de la película o del sistema óptico: aún no se clasifican automáticamente.

Casos concretos para revisión:

- Primera secuencia, 03438–03461: material muy claro; la perforación se confunde con áreas vecinas en el umbral y el prototipo rechaza 23 de 24 estimaciones.
- Primera secuencia, 12063–12086: discontinuidad grande, visible especialmente en 12075, con banda oscura y cambio de posición del fotograma. Se conserva como candidata a empalme o incidencia de transporte; no se identificó inequívocamente cinta adhesiva.
- Primera secuencia, 19816–19839: transición hacia material claro con rayas y pérdida de contraste de la perforación.
- Segunda secuencia, 17911–17934: contenido de bajo contraste; la perforación continúa siendo útil mientras el registro por contenido se rechaza.
- Segunda secuencia, 21674–21697: cambio severo de geometría; al final aparecen perforaciones a la derecha y en posiciones distintas. Los metadatos muestreados siguen indicando orientación 1. Se necesita segmentar y recalibrar, no aplicar un desplazamiento extremo como si fuera continuidad normal.

El muestreo permite localizar problemas, pero no descarta otros empalmes, daños o variaciones entre las muestras.

## Prototipo ejecutado

El análisis obtiene una imagen flotante de 1014 × 760 desde los sitios verdes del RAW, corrige el nivel negro declarado y reduce espacialmente. Los DNG se abren para lectura; no se copiaron secuencias completas. Los datos reducidos y vídeos son auxiliares de diagnóstico.

Se comparan cuatro variantes sobre tramos de 24 fotogramas:

1. **Contorno:** centro de una perforación candidata en tres umbrales; rechaza recorte, ambigüedad y sensibilidad excesiva al umbral.
2. **Referencia física con ECC:** inicialización por contorno y refinamiento traslacional de la región de la perforación y su margen inmediato.
3. **Contenido:** correlación de fase en una región interior de la imagen, separada de la perforación.
4. **Híbrido conservador:** acepta ECC cuando concuerda con el contorno; mide el desacuerdo con el contenido, pero no elimina automáticamente ese movimiento.

La segunda y cuarta variantes **no incorporan todavía una referencia física independiente de la perforación**. El experimento constituye una primera línea de base y una prueba de la separación entre estimación y renderizado, no una evaluación completa de todas las combinaciones propuestas.

La selección parte de las 48 muestras: posición temprana/intermedia, posición vertical extrema, luminosidad alta, fallos de detección y final. Se ampliaron dos ventanas problemáticas de la primera secuencia. Los resultados finales, cobertura y tiempos están en `results/experiment_summary.json` y `results/physical_cohort_metrics.json`.

Se ejecutaron **14 ventanas, 336 fotogramas**: el híbrido aceptó 267 y dejó 69 para revisión (79,5 % y 20,5 % respectivamente). Esta selección enfatiza casos difíciles y no estima la tasa de éxito de las bobinas completas. La suma de lectura y estimación fue de 95,96 segundos, excluyendo creación de vídeos, gráficos y verificaciones; no es una medición de renderizado de producción. Los resultados ocupan aproximadamente 469 MB, frente a 768 GB de fuentes.

### Resultados iniciales y significado de la métrica

| Tramo | Fotogramas comunes a las cuatro variantes | RMS inicial de la perforación | RMS después de ECC/híbrido |
|---|---:|---:|---:|
| Primera, 00000–00023 | 23 | 40,267 px | 0,427 px |
| Primera, 10338–10361 | 24 | 4,208 px | 0,336 px |
| Primera, 19816–19839 | 12 | 9,308 px | 0,448 px |
| Segunda, 00000–00023 | 20 | 120,541 px | 0,368 px |
| Segunda, 11308–11331 | 16 | 4,247 px | 0,238 px |

RMS es la dispersión bidimensional del centro respecto de su media, en píxeles originales. Se calcula sobre exactamente los mismos fotogramas de cada fila. **Es consistencia interna:** el centro se mide sobre la misma perforación empleada para estimar el movimiento. El método de centroide obtiene casi cero por construcción; no demuestra ser más preciso que ECC. Tampoco se ha medido aquí el error de una referencia independiente después del remuestreo.

El registro por contenido deja RMS de perforación de 164,964 y 117,553 px en los dos primeros tramos de la tabla, frente a 0,427 y 0,336 px de ECC. Esto demuestra desacuerdo entre referencias, no identifica por sí solo cuánto corresponde a paneo, objetos, paralaje o fallo algorítmico. En varios tramos el contenido no ofrece suficientes detecciones aceptadas para una comparación de cuatro métodos. Las métricas adicionales de cohorte física no exigen que el contenido sea válido.

Los vídeos usan 12 fps únicamente para inspección, sin afirmar que esa sea la cadencia de filmación. Los fotogramas rechazados aparecen sin corrección; la comparación lateral los marca como REVISAR. Hay bordes negros por desplazamiento y posible suavizado de interpolación; todavía no se evaluó cuantitativamente la pérdida de detalle ni se fijó un recorte de salida.

### Verificaciones

Tres pruebas automatizadas pasan: desplazamientos conocidos con escena que se mueve independientemente, rechazo de imagen vacía/perforación recortada y signo/escala de coordenadas a resolución original. La prueba sintética incluye desplazamientos fraccionarios; exige error inferior a 0,6 píxel de análisis, equivalente a 2,4 píxeles originales. Es una comprobación de funcionamiento, no una especificación de precisión alcanzada en película real.

Se generaron dos imágenes diagnósticas completas de 4056 × 3040 en RGB16, una por secuencia, para comprobar el renderizado separado y la profundidad de salida. Es PNG lineal con parámetros documentados en un JSON; no se estableció como formato de posproducción. Transformar directamente el mosaico CFA con desplazamientos fraccionarios mezclaría posiciones de color: el adaptador de prueba revela antes de aplicar una sola transformación geométrica. Los DNG originales conservan todas las opciones de revelado.

Se vuelven a calcular SHA-256 de las 48 muestras para detectar cambios respecto de la inspección. Es una verificación muestreada, no un hash exhaustivo de los 768 GB.

## Investigación de código existente

Las referencias siguientes fijan la revisión consultada, porque comportamiento y licencias pueden cambiar. No se ejecutaron estos programas contra las digitalizaciones ni se incorporó su código al prototipo.

| Proyecto | Hallazgo en el código | Uso propuesto y limitación |
|---|---|---|
| AfterScan | `match_template` combina umbralización y `TM_CCOEFF_NORMED`; `calculate_frame_displacement_with_templates` y `stabilize_image` organizan desplazamiento/aplicación. MIT. | Primera comparación especializada R8/S8. Evaluar plantillas personalizadas y gestión de fallos; separar del GUI y revisar lectura/salida antes de integrarlo. [Código](https://github.com/jareff-g/AfterScan/blob/6426ea4cb6e49839e65d0dceccbb9803a8fd41b2/AfterScan.py#L4187), [licencia](https://github.com/jareff-g/AfterScan/blob/6426ea4cb6e49839e65d0dceccbb9803a8fd41b2/LICENSE.md). |
| PerfPan | `algo::compare_frame` puntúa coincidencia binaria dando más peso a la perforación; búsqueda exhaustiva o por gradiente y umbral de imagen vacía. El encabezado declara GPL sin versión explícita. | Referencia especializada para traslaciones y revisión mediante registros/hints. Su entrada de detección exige binario Y8; no confundirla con el formato de imagen máster. Confirmar términos exactos antes de reutilizar código. [Implementación](https://github.com/arnean/PerfPan/blob/4559751740fa18829799af1e771c61d6645a0268/perfpan_impl.cpp#L118). |
| Stabilo | `calculate_transformation_matrix` calcula corriente→referencia desde correspondencias, con afín/homografía según configuración; puede reutilizar la última matriz si falla. MIT. | Útil para comparar registro de contenido y máscaras. Ese fallback debe convertirse en estado explícito de revisión; no autoriza a eliminar movimiento cinematográfico. [Código](https://github.com/rfonod/stabilo/blob/5ea5aa9f20f2be3e242a0633c1c04bb502c0ca5d/stabilo/stabilo.py#L848), [licencia](https://github.com/rfonod/stabilo/blob/5ea5aa9f20f2be3e242a0633c1c04bb502c0ca5d/LICENSE). |
| vid.stab | `vsMotionDetection` y `calcFieldTransPlanar` estiman movimientos locales por campos. La revisión consultada declara LGPL-2.1-or-later; versiones hasta 1.1.2 eran GPL. | Comparador de estabilización general y diseño de análisis separado de aplicación. No usar su suavizado de cámara como objetivo físico sin validación. [Código](https://github.com/georgmartius/vid.stab/blob/e2445c4081658318223762a696eb1c645c2d7168/src/motiondetect.c#L191), [licencia](https://github.com/georgmartius/vid.stab/blob/e2445c4081658318223762a696eb1c645c2d7168/LICENSE), [cambio de licencia](https://github.com/georgmartius/vid.stab/blob/e2445c4081658318223762a696eb1c645c2d7168/RELICENSE.md). |
| Super8FilmScanner | `detectSproket` usa desenfoque, ecualización, umbral, mayor contorno y rectángulo mínimo. Si no detecta contorno devuelve coordenadas ficticias constantes. GPLv3 en LICENSE. | Referencia útil de detección/recorte; no trasladar el fallback ficticio. El supuesto de una perforación completa no se cumple siempre aquí. [Código](https://github.com/stuartpittaway/Super8FilmScanner/blob/d8ded95a0a818c9caa1d2357ad59af851461c2a9/Python/ImageRegistrationCropping.py#L90), [licencia](https://github.com/stuartpittaway/Super8FilmScanner/blob/d8ded95a0a818c9caa1d2357ad59af851461c2a9/LICENSE). |
| ComusMFG/FilmScanner | `detect_sprocket_holes` emplea umbral inverso y contornos; `frame_tracker.py` agrupa candidatos de captura continua. README conserva un marcador de licencia sin especificar. | Menor prioridad: su adquisición y polaridad difieren. No reutilizar código sin aclarar licencia. [Detector](https://github.com/ComusMFG/FilmScanner/blob/539155e26537a79bfbab50182d5c14c58549ddcf/src/sprocket_detector.py), [README](https://github.com/ComusMFG/FilmScanner/blob/539155e26537a79bfbab50182d5c14c58549ddcf/README.md#L310). |

OpenCV proporciona [ECC traslacional y euclídeo](https://docs.opencv.org/4.13.0/dc/d6b/group__video__track.html) y [correlación de fase](https://docs.opencv.org/4.13.0/d7/df3/group__imgproc__motion.html), suficientes para construir la primera comparación sin implementar optimizadores desde cero. ECC exige buena inicialización y puede fallar; el prototipo registra ese fallo. El siguiente comparador de contenido sería flujo óptico disperso con prueba de ida y vuelta y ajuste robusto, antes de modelos más complejos.

Hagiwara, Abe y Kawamata proponen estimación subpíxel de desplazamiento de película mediante correlación de fase y ajuste cuadrático. Es un antecedente específico para comparar precisión, no una prueba de que toda correlación entre escenas identifique transporte. [Artículo de 2004 y resumen](https://doi.org/10.2299/jsp.8.421).

La documentación de [Lasergraphics sobre registro](https://lasergraphics.com/film-registro-methods.html) describe el uso óptico de múltiples perforaciones. Motiva estudiar observaciones múltiples; sus cifras comerciales no se transfieren a Gugusse. La [guía de Kodak](https://www.kodak.com/content/products-brochures/Film/kodak-essential-reference-guide-for-filmmakers.pdf) y su [FAQ](https://www.kodak.com/en/motion/page/frequently-asked-questions/) son puntos de partida para separar tipos de perforación, paso y configuración, especialmente en 16 y 35 mm. Las dimensiones nominales no se usaron aún como calibración.

## Arquitectura recomendada

Mantener módulos separados para inventario/lectura, observaciones físicas, estimadores, decisión/confianza, transformaciones persistentes y renderizado. Guardar raíz de secuencia, nombre y propiedades de fuente, referencia, geometría, convención de coordenadas, método, calidad y causa de rechazo. La confianza actual es heurística y no una probabilidad calibrada.

Cada perfil cinematográfico debe definir ancho nominal, disposición de perforaciones, dimensiones y tolerancias, paso, perforaciones por fotograma, variantes, orientación y fuente documental. Un perfil de captura independiente debe definir aumento píxeles/mm, ROI, orientación observada, márgenes y posible distorsión óptica. En 35 mm no basta con indicar el ancho: deben distinguirse tipo de perforación y configuración del fotograma. En 9,5 mm la disposición requiere un detector diferente. Los valores no verificados quedan sin definir y el perfil no se activa.

Comenzar por traslación. La rotación solo se incorporará si referencias suficientemente separadas permiten estimarla y una evaluación demuestra mejora. Escala, perspectiva y deformaciones requieren evidencia adicional; no deben compensar automáticamente movimientos de escena ni variación fotográfica original.

Para un RAW, estimar sobre una representación sencilla no obliga a usarla como imagen de salida. Componer las transformaciones y aplicar una sola interpolación sobre el revelado acordado. El formato final, profundidad, color, recorte y cadencia se seleccionarán al comprobar el proyecto real de Resolve. Los PNG/MP4 presentes son diagnósticos, no decisiones de entrega.

## Siguiente comparación decisiva

1. Anotar manualmente referencias en las ventanas problemáticas y en escenas con paneo; reservar parte de ellas para validación independiente, sin ajustar umbrales sobre ese conjunto.
2. Separar por segmentos las transiciones y cambios de geometría. Revisar falsos positivos y falsos rechazos, incluyendo material claro y perforaciones parciales. El fallo del detector no prueba que la referencia sea irrecuperable.
3. Comparar contorno, plantilla AfterScan/PerfPan, ECC y referencias adicionales realmente visibles. Medir cobertura y error en los mismos fotogramas; no premiar un algoritmo solo por rechazar los casos difíciles.
4. Con el proyecto o exportación de Resolve, sincronizar fotogramas, escala y recorte. Comparar residuo físico independiente, conservación del movimiento de escena, artefactos, pérdida de detalle y tiempo. Un máster recortado sin perforación requerirá anotaciones o transformaciones originales para medir registro físico.
5. Elegir el renderizado de producción únicamente después de esa comparación. Mantener los casos ambiguos en revisión manual, sin inventar correcciones.

Las carpetas DNG no contenían una referencia de Resolve. La exportación facilitada después se analizó por separado en [Comparación con Resolve](COMPARACION_RESOLVE.md); la comparación integral de calidad, cobertura y renderizado de producción sigue pendiente.
