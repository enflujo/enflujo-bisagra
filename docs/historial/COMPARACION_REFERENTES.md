# Referentes frente al bisagra actual

## Preparación de imagen y visor: revisión del 1 de diciembre de 2026

**Ampliación para uso avanzado:** en Fuente, **Preparar imagen para el motor…**
compara el original con la intensidad de análisis y ofrece suavizado gaussiano
(sigma de 0 a 2 píxeles de análisis) y CLAHE (límite de 0 a 3; cero desactiva).
Ambos están desactivados por defecto. La rejilla CLAHE es 8×8; utiliza niveles
de 8 bits y devuelve intensidades flotantes normalizadas. La vista de bordes
normalizados es solo diagnóstica. La intensidad se presenta sin gamma adicional
para inspeccionar los mismos valores preparados que utiliza el motor.

Los ajustes se guardan en `preparacion_imagen` del proyecto y del perfil de
calibración; la calibración, las muestras y el trabajador comparten la misma
función de preparación. Cambiarlos invalida la propuesta y exige detectar de
nuevo. Se mantienen las comprobaciones de contraste, ambigüedad, ida/vuelta y
consenso; mejorar el aspecto del contorno no concede validez a una medida.
La preparación forma parte del código y los parámetros verificados del análisis.
Se pueden abrir y revisar los análisis anteriores conservando sus medidas.

Se inspeccionaron de nuevo las copias de código fijadas y verificadas en
`results/revision_referentes_20261130/manifest.json`. Las siguientes decisiones
son una evaluación de aplicabilidad; no un ensayo comparativo de precisión.

| Preparación | Evidencia en los referentes | Aplicación y límite en este proyecto |
|---|---|---|
| Contraste local | [Stabilo](https://github.com/rfonod/stabilo/blob/5ea5aa9f20f2be3e242a0633c1c04bb502c0ca5d/stabilo/stabilo.py), `_create_transformer` y extracción: CLAHE opcional, `clipLimit=1.0`, rejilla 8×8. | Candidato para regiones de bajo contraste, con límite de amplificación. Puede resaltar grano y rayas; no activarlo para toda bobina por defecto. El ensayo adaptable ya normaliza por percentiles locales y rechaza contraste insuficiente; eso no equivale a CLAHE. |
| Suavizado leve | [Super8FilmScanner](https://github.com/stuartpittaway/Super8FilmScanner/blob/d8ded95a0a818c9caa1d2357ad59af851461c2a9/Python/ImageRegistrationCropping.py), `detectSproket`: Gaussian 3×7; [vid.stab](https://github.com/georgmartius/vid.stab/blob/e2445c4081658318223762a696eb1c645c2d7168/src/motiondetect.c), `vsMotionDetection`: box blur antes de medir. | Útil contra ruido fino antes de extraer bordes. Ya usamos Gaussian 3×3, sigma 0,7, en esa ruta. Aumentar el radio puede borrar esquinas o sesgar contornos pequeños; el tamaño debe relacionarse con la referencia y la resolución de análisis. |
| Umbrales adaptados al contraste | [AfterScan](https://github.com/jareff-g/AfterScan/blob/6426ea4cb6e49839e65d0dceccbb9803a8fd41b2/AfterScan.py), `match_template`: barrido de umbrales y Otsu opcional para bajo contraste. PerfPan compara ventanas binarias y exige suficientes píxeles de ambas clases. | Ya calibramos con percentiles de la región, varias fracciones y persistencia entre umbrales, con ambas polaridades. Otsu sería una hipótesis adicional cuando haya dos clases separables; no garantiza una perforación ni debe reemplazar el detalle de intensidad usado para refinar a subpíxel. |
| Ecualización global | Super8FilmScanner aplica `equalizeHist` antes del umbral fijo. | No adoptarla globalmente: el histograma de la escena puede cambiar aunque el soporte no se mueva. Preferir medir el contraste dentro de la referencia física y comprobar repetibilidad. |
| Bordes y máscaras físicas | Nuestro seguimiento ya tiene correlación de gradientes, refinamiento por contorno y máscaras del soporte. Stabilo separa máscaras y extracción de correspondencias. | Útiles cuando varía la luminosidad alrededor del hueco. Excluir el sensor, las zonas ocultas y la escena; exigir información en ambos ejes, ida/vuelta y acuerdo entre regiones. Los bordes también resaltan daño: no bastan por sí solos. |

La propuesta para ampliar la preparación es evaluar opciones por **captura o
tramo calibrado**, usando el mismo procedimiento en referencia y fotogramas,
con sus parámetros guardados. Comparar primero la ruta actual con contraste
local limitado o suavizado leve sobre muestras del tramo. Decidir por error de
posición, repetibilidad, ambigüedad y falsos registros, no por lo atractivo que
quede el contraste ni por la cantidad de cuadros aceptados. Un cambio de
geometría o empalme necesita recalibración; no se arregla con más filtros.
CLAHE ya se ofrece como opción avanzada, sin activación automática. Otsu
adicional queda como candidato para ese ensayo. Tampoco se incorporan enfoque fuerte,
morfología que altere el hueco ni limpieza temporal que mezcle posiciones.

### Separación implementada

Fuente, comparación antes/después, avance durante el análisis, revisión manual
y comparación del ensayo adaptable muestran ahora una copia del **original en
color**. La imagen monocroma y las preparaciones de detección siguen siendo
internas. Las matrices se aplican sobre la copia visible en la misma base de
coordenadas del análisis; los recuadros y el contorno de revisión conservan su
alineación. Una fuente monocroma sigue viéndose monocroma.

PNG/JPEG/TIFF conservan sus valores codificados, reducidos a 8 bits para el
visor, sin aplicar la gamma adicional que antes usaba el diagnóstico gris.
DNG requiere revelado: se reutiliza la previsualización Bayer con balance de
blancos de cámara y curva de visualización, sin brillo automático. Por tanto,
«sin filtros de análisis» no significa RAW visible sin revelado ni una prueba
de color con gestión ICC. La entrega sigue leyendo los originales.

Las cachés de pares y los vídeos comparativos tienen versión nueva (`layout=3`);
los antiguos en gris se pueden regenerar sin repetir la estimación. Los bloques
de vídeo nuevos usan `preview_parts_color` para evitar mezclar ambos aspectos
al reanudar. La separación inicial del visor no modificó la medición; la
ampliación avanzada posterior incorpora preparación opcional a la lectura de
análisis y a la firma del motor, manteniendo la geometría de píxeles.

Se comprobaron pares reales de Santa 9,5 mm y Castle desde los DNG y matrices
guardados (`results/vista_color_santa-9.5mm01.png` y
`results/vista_color_castle8mm_corregido.png`). `test_vista_original.py` comprueba
valores visibles de PNG/TIFF de 8/16 bits y monocromos, geometría reducida,
matrices idénticas con/sin previsualización, rechazo sin corregir, invalidación
por cambios del original y color en revisión con su contorno superpuesto.

## Revisión de código del 30 de noviembre: geometría adaptable

Se volvieron a descargar e inspeccionar las revisiones fijadas en esta tabla.
Las rutas y SHA-256 están en
`results/revision_referentes_20261130/manifest.json` (resultado local no distribuido: `results/revision_referentes_20261130/manifest.json`).
Es una revisión de estrategias, no una comparación de precisión entre motores.
Las fuentes de consulta se guardan en `results`; no se incorporó su implementación
al paquete distribuido.

| Código inspeccionado | Estrategia y límite concreto | Decisión en nuestro motor experimental |
|---|---|---|
| AfterScan, `AfterScan.py`, `match_template` (4187–4290) | Ajusta umbrales, contempla Otsu en bajo contraste, pondera la posición y reintenta con padding. Sus plantillas están asociadas a formatos; un buen máximo de correlación no demuestra identidad física. | Normalización local independiente del contraste y la polaridad; máscaras de píxeles realmente observables. El padding aporta un lienzo, nunca evidencia de un borde fuera del sensor. |
| PerfPan, `perfpan_impl.cpp`, `algo` y cálculo de `xpan/ypan` (120–173, 443–480) | Puntúa ventanas binarias, comprueba búsqueda al límite, registra puntuaciones; `copy_on_limit` puede reutilizar el desplazamiento anterior. Es una estimación de traslación. | Mantener límites de captura y diagnósticos. Si falta giro observable, conservar el resultado ya medido del mismo cuadro, sin presentar la matriz del cuadro anterior como nueva evidencia. |
| Stabilo, `stabilo/stabilo.py`, `_create_transformer`, `calculate_transformation_matrix` (446–461, 848–898) | Referencia fija, máscaras, correspondencias y estimación robusta separadas. Puede estimar afín/homografía y, ante fallo, reutilizar `trans_matrix_last_known` con inliers inválidos. | Separar medición, decisión y entrega; comprobar información angular y consenso por región. Mantener el contrato rígido en píxeles originales. No tomar movimiento de la escena como movimiento del soporte ni incorporar escala/perspectiva sin evidencia física. |
| vid.stab, `src/localmotion2transform.c`, `vsMotionsToTransform`, `vsSimpleMotionsToTransform` (206–268, 370–394), y `src/motiondetect.c` | Descarta campos por calidad y residuo antes de la transformación. La ruta simple omite giro con menos de seis campos o demasiada dispersión angular. | Contar regiones físicas independientes; el número de píxeles o máscaras de un mismo hueco no suma votos independientes. Descartar desacuerdo angular. El grafo utiliza incrementos medidos, sin una penalización de suavidad que borre movimientos reales. |
| Super8FilmScanner, `Python/ImageRegistrationCropping.py`, `detectSproket` (90–149) | Ecualiza, umbraliza, elige el contorno mayor y calcula `minAreaRect`; comenta que espera un hueco completo. Sin contornos devuelve valores ficticios. | Reutilizar la idea de calibración por captura, sin fijar contorno completo ni dimensiones universales. No interpretar la caja cortada por el sensor como un rectángulo físico ni devolver observaciones ficticias. |

### Defectos identificados en nuestro ensayo y cambios hechos

El primer corredor estaba fijado a una bobina y exigía exactamente dos
perforaciones parciales. Además, la identidad de transporte se elegía para todo
el tramo, se cargaban todas sus imágenes y el grafo resolvía matrices densas.
Esas restricciones eran del prototipo, no de la observabilidad de la rotación.

La aplicación ahora ofrece **Análisis → Probar estabilización adaptable…** y el
mismo botón en **Procesamiento**. Trabaja sobre un análisis habitual guardado,
con una o varias referencias completas, parciales o mixtas. No hay una rama
por formato ni por overscan. Las referencias físicas adicionales verificadas
pueden aportar textura; un borde recto por sí solo no demuestra una pose 2D
completa. Las hipótesis de transporte solo se ensayan entre perforaciones
compatibles; no se presupone una relación temporal entre marcas adicionales.

La medición usa contraste local, validez del sensor, información angular después
de eliminar traslación, ajuste en ambos sentidos, cierre y acuerdo entre máscaras.
Las regiones que discrepan no se promedian por conveniencia. La identidad de
transporte se comprueba en ventanas locales de hasta 64 enlaces y se descarta
si es ambigua; las pérdidas de traducción válida cortan los enlaces. El ajuste
angular tiene memoria lineal y la lectura conserva solo referencia y capturas
vecinas. Las observaciones y sus motivos se guardan en
`mediciones_adaptables.json`; `resumen_adaptable.json` cuenta aplicaciones y
conservaciones del resultado previo. El proyecto y vídeo nuevos no sustituyen
al trabajo de origen. Las revisiones manuales se conservan.

### Alcance y validación pendiente

Esto amplía la geometría admitida; no demuestra corrección universal. El ensayo
todavía necesita una calibración física válida y una traslación previamente
aceptada. No repara por sí solo la detección inicial, originales ilegibles,
deformación no rígida, falta de soporte visible ni cambios de geometría que
necesiten otra calibración. Tampoco incorpora aún varias calibraciones por
bobina ni identifica automáticamente todos los empalmes. Las ventanas de
identidad reducen una suposición global, pero no equivalen a detectar empalmes.

Los umbrales de correlación, dispersión y variación de punzonado son criterios
empíricos guardados en cada ensayo; no son incertidumbre estadística calibrada.
Los materiales repetitivos pueden impedir reconocer la misma perforación:
entonces se usan observaciones absolutas válidas o se conserva el resultado
anterior, con un motivo explícito. Con una sola perforación hay menos contraste
entre hipótesis de forma y giro real; debe incluirse en el conjunto de evaluación.

Las pruebas cubren contornos completos y cortados, polaridades, orientación,
bajo contraste, desacuerdo, identidad ambigua, saltos reales, ausencia de
referencia angular, decisiones manuales, cancelación y entrega independiente.
Un grafo sintético de 5000 cuadros verifica el ajuste lineal sin suavizar un
salto conocido. La pasada real 470–490 conserva las huellas del trabajo de
3505 cuadros. Esto no sustituye ensayos con otras bobinas: registrar formato,
captura, daño, tramo, casos falsamente corregidos y casos sin resolver permitirá
comparar cobertura **y error**, incluyendo materiales reservados sin reajustar
los umbrales sobre ellos.


**Actualización del 11 de noviembre:** la preparación de la versión publicable separa vistas, estimación y entrega; integra revisión, añade proyectos y desacopla cadencia de identidad de cuadros. Las decisiones, fuentes revisadas de nuevo y mediciones están en [PREPARACION_PUBLICACION.md](PREPARACION_PUBLICACION.md). No se ha comparado todavía velocidad ni error entre motores con una prueba independiente.

Consulta de documentación y código realizada el **10 de noviembre de 2026**, con revisiones fijadas abajo. Se compara arquitectura y flujo de trabajo; no se ejecutó un benchmark de error o velocidad entre los cinco motores. La observación visual del usuario sobre Resolve es valiosa, pero todavía no constituye una comparación cuantitativa con verdad independiente.

El estado de la solicitud al 11 de noviembre (nota de sesi?n local no distribuida) separa lo implementado de lo pendiente e incluye la revisión de interfaz por tramos.

| Referente y revisión | Idea útil comprobada | Situación en bisagra |
|---|---|---|
| [AfterScan, 6426ea4](https://github.com/jareff-g/AfterScan/tree/6426ea4cb6e49839e65d0dceccbb9803a8fd41b2) | Su FrameSync permite recorrer cuadros problemáticos, ajustar desplazamientos y guardar correcciones; el análisis de registros ayuda a encontrar fallos. | Ya hay revisión por cuadro, arrastre, historial separado, navegación a pendientes y mapa temporal. Falta una vista gráfica detallada de calidad y desplazamientos. |
| [PerfPan, 4559751](https://github.com/arnean/PerfPan/tree/4559751740fa18829799af1e771c61d6645a0268) | Referencia global elegida y `hintfile` para offsets revisados que sustituyen el cálculo; registra puntuaciones y recorte. | Referencia fija, matrices reutilizables y correcciones manuales auditables. Conserva rechazo explícito cuando no existe una corrección; no se atribuye validez a una matriz anterior. |
| [Stabilo, 5ea5aa9](https://github.com/rfonod/stabilo/tree/5ea5aa9f20f2be3e242a0633c1c04bb502c0ca5d) | Separa referencia, registro y aplicación; máscaras para excluir contenido dinámico y rutas CPU/GPU diferenciadas por etapa. | Registro físico separado de render/exportación, perfiles y medidas por etapa. No se sustituyeron perforaciones por features de la escena ni se incorporaron dependencias de aprendizaje. |
| [vid.stab, e2445c4](https://github.com/georgmartius/vid.stab/tree/e2445c4081658318223762a696eb1c645c2d7168) | Dos pasadas y archivo de transformaciones; insiste en conservar el mismo orden y cantidad de cuadros entre detección y aplicación. | Análisis persistente, entrega desde originales y mapeo por nombre/ordinal. Las exclusiones de vídeo son explícitas y documentan el cambio de duración; Fusion conserva la correspondencia temporal. |
| [Super8FilmScanner, d8ded95](https://github.com/stuartpittaway/Super8FilmScanner/tree/d8ded95a0a818c9caa1d2357ad59af851461c2a9) | Su alineado OpenCV usa dimensiones de perforación medidas mediante muestras, configuración guardada y ajustes manuales. | Calibración propia de cada captura, comprobaciones temporales y perfiles separados de la identidad del formato. Falta visualizar mejor la distribución de tamaño/contraste y gestionar múltiples calibraciones por bobina. |

AfterScan es especialmente relevante para la usabilidad: sus funciones de revisión y guardado de cuadros corregidos aparecen en [AfterScan.py](https://github.com/jareff-g/AfterScan/blob/6426ea4cb6e49839e65d0dceccbb9803a8fd41b2/AfterScan.py); [su guía de interfaz](https://github.com/jareff-g/AfterScan/wiki/AfterScan-user-interface-description) distingue generación de cuadros y generación de vídeo. bisagra incorporó la separación de etapas, la revisión explícita y la navegación a fallos, manteniendo las estimaciones originales sin editar.

PerfPan aporta un patrón directo para reutilizar medidas y corregir excepciones: [su README](https://github.com/arnean/PerfPan/blob/4559751740fa18829799af1e771c61d6645a0268/README.md) explica registro e indicaciones manuales por cuadro, y por qué la ventana debe dejar espacio suficiente al desplazamiento. Esa última condición coincide con el fallo de ventana corregido en bisagra. Su búsqueda y sus límites no son una validación de los umbrales de bisagra; cada motor necesita ensayos propios.

Sobre aceleración, [la guía CUDA de Stabilo](https://github.com/rfonod/stabilo/blob/5ea5aa9f20f2be3e242a0633c1c04bb502c0ca5d/docs/cuda.md) detalla requisitos de compilación y diferencias entre detección, matching, estimación y warp. De ahí resulta útil medir etapas y transferencias antes de portar una operación. La RTX 3090 disponible y NVENC operativo no hacen que el ECC o las correlaciones de bisagra se ejecuten automáticamente en GPU.

La documentación de [vid.stab](https://github.com/georgmartius/vid.stab/blob/e2445c4081658318223762a696eb1c645c2d7168/README.md) refuerza la necesidad de una correspondencia inequívoca de cuadros. bisagra añade un inventario de originales y hashes de configuración, pero todavía necesita un conjunto amplio de películas para comparar preservación del movimiento, cobertura y falsos registros frente a motores que siguen contenido.

En [ImageRegistrationCropping.py](https://github.com/stuartpittaway/Super8FilmScanner/blob/d8ded95a0a818c9caa1d2357ad59af851461c2a9/Python/ImageRegistrationCropping.py) se inspeccionaron calibración de tamaño, cola de escritura y ajuste manual. La idea de separar captura, alineado y entrega es aprovechable. Sus tamaños y encuadres no se convirtieron en constantes universales para 8, 9,5, 16 o 35 mm.

## Qué está resuelto y qué falta comparar

El avance actual es un flujo local completo de referencia física → matrices guardadas → revisión → entrega, con pausa, continuación y avances congelados. La conservación de fuentes y de medidas rechazadas es auditable. La cobertura mejoró en muestras cortas y una pasada parcial conservó 8.178 matrices aceptadas de 8.224 medidas. Esa tasa no mide el error verdadero ni demuestra superioridad sobre otro programa.

Las próximas comparaciones útiles necesitan:

1. El mismo revelado y los mismos cuadros para todos, incluyendo entradas difíciles y tramos reservados sin ajustar parámetros con ellos.
2. Puntos físicos anotados independientemente, error en píxeles originales y tasa de registros falsos, además del porcentaje aceptado.
3. Separar tiempo de lectura RAW, registro, revisión y exportación. El planar tracking de Resolve y un proceso que además lee DNG y prepara vídeo no representan la misma carga de trabajo.
4. Comprobar que el movimiento cinematográfico permanece, y medir incertidumbre cerca de empalmes, perforaciones dañadas y cambios de geometría.

No se instaló ni se incorporó implementación de estos repositorios. Se desarrollaron las funciones de bisagra con su arquitectura existente. AfterScan y Stabilo declaran MIT; vid.stab LGPL-2.1; Super8FilmScanner GPL-3.0. PerfPan declara GPL en la cabecera inspeccionada de `perfpan_impl.cpp`, sin versión especificada allí. Las revisiones y rutas inspeccionadas quedan en `results/reference_audit_20261110.json`.
