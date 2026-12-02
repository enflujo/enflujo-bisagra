# Comparación de rotación entre los DNG y la exportación de Resolve

Fecha: 9 de noviembre de 2026.

**En los cinco tramos examinados, la exportación presenta oscilaciones angulares rápidas mayores que las de los DNG correspondientes.** La variante de solo traslación evita añadir esas oscilaciones. Esto demuestra una ventaja concreta para este defecto, no superioridad general de la estabilización: el prototipo todavía rechaza 22 de los 180 fotogramas de estas pruebas.

## Exportación recibida y sincronización

Archivo de entrada: `D:\EF_26_00030-31.mov`, abierto únicamente para lectura.

| Propiedad | Valor observado |
|---|---|
| Tamaño | 145.377.140.418 bytes |
| Vídeo | Apple ProRes 422 HQ, 4056 × 3040 |
| Píxeles | YUV 4:2:2, 10 bits, rango de vídeo |
| Etiquetas de color | BT.709 para primarias, transferencia y matriz |
| Cadencia y duración | 24 fps, 26.640 cuadros, 18:30 |
| Timecode inicial | 01:00:00:00 |
| Audio | PCM 24 bits, estéreo, 48 kHz; no procesado |

La perforación sigue visible. La secuencia DNG contiene 19.840 imágenes, por lo que no se puede comparar por igualdad de índices.

Cinco anclajes distribuidos y ocho comprobaciones adicionales encajan con **18 DNG por segundo de vídeo**. Se utilizó `cuadro_MOV = ceil(4 × índice_DNG / 3)`. La búsqueda local en siete DNG consecutivos confirmó que los cuadros predichos tenían más correspondencias y menor error que sus vecinos; también identificó cuadros MOV duplicados. Esto apoya la correspondencia utilizada en los tramos examinados. No se certificó la sincronización de toda la bobina ni el contenido adicional del final: 19.840/18 ≈ 1102,22 s, frente a 1110 s del MOV.

Todos los tiempos siguientes se cuentan desde el inicio del archivo. En una visualización que conserve el timecode inicial, 02:20 corresponde aproximadamente a 01:02:20:00.

## Cómo se midió

Primero se tomaron 370 muestras, una cada tres segundos. La orientación de la perforación mediante rectángulo mínimo sirvió para seleccionar candidatos, pero solo aceptó 149 muestras y mostró cuantización y sensibilidad a irregularidades. **No se utiliza esa orientación como prueba principal de la rotación real.**

Después se analizaron cinco ventanas de 36 DNG cada una, a cadencia de origen: 180 imágenes y sus cuadros correspondientes del MOV. En cada par DNG→MOV se ajustó una transformación de similitud usando características SIFT de una región amplia del contenido, excluyendo la perforación. Los 180 pares superaron el criterio de registro. Las medianas por tramo fueron de 703 a 1007 correspondencias aceptadas, con error mediano de ajuste de aproximadamente 0,56 a 1,33 píxeles originales. El análisis usa copias reducidas a un cuarto; no altera el MOV ni los DNG.

Este registro estima la rotación presente en la exportación respecto de **ese mismo fotograma original**. No necesita suponer que los movimientos entre fotogramas son defectos de escaneo.

Para observar el efecto sobre la escena se registró además cada DNG contra una referencia común dentro de su ventana. Se compuso su ángulo con la rotación DNG→MOV para obtener la trayectoria angular de la exportación. Ambas trayectorias se centraron por su mediana únicamente para dibujarlas. El cambio RMS entre muestras consecutivas no elimina tendencias ni paneos. Se calcularon las dos métricas sobre los mismos pares válidos; una de las ventanas tiene 35 registros de escena válidos de 36.

La trayectoria de escena incluye movimiento cinematográfico y posible movimiento físico. **No se propone estabilizarla a cero:** se usa para comprobar si aparecen oscilaciones rápidas adicionales tras el procesamiento.

## Resultados

| Tiempo inicial del MOV | DNG | Cambios angulares RMS del original | Cambios angulares RMS de Resolve | Relación | Mayor cambio de la rotación aplicada entre DNG consecutivos |
|---|---|---:|---:|---:|---:|
| 00:23 | 00414–00449 | 0,053° | 0,292° | 5,6× | 0,602° |
| 00:47 | 00846–00881 | 0,061° | 0,333° | 5,5× | 0,624° |
| 02:20 | 02520–02555 | 0,053° | 0,343° | 6,5× | 0,673° |
| 10:05 | 10890–10925 | 0,133° | 0,356° | 2,7× | 0,446° |
| 13:56 | 15048–15083 | 0,177° | 0,324° | 1,8× | 0,395° |

La última columna mide cambios de la transformación DNG→MOV; las columnas RMS describen la trayectoria de escena. Son magnitudes relacionadas, pero distintas. Los intervalos se muestrean a 18 fps, omitiendo las repeticiones introducidas al exportar a 24 fps.

Un giro de 0,673° desplaza aproximadamente 23,5 píxeles un punto situado a 2000 píxeles del centro de giro. Es una ilustración geométrica, no una medición del pivote utilizado por Resolve.

El caso de 00:47 se seleccionó inicialmente como posible control por su perforación aparentemente vertical. La medición de imagen amplia mostró que tampoco era un control estable. No se encontró todavía un tramo validado como libre del problema mediante este muestreo; no se concluye que toda la película lo padezca ni se contradice la existencia de secciones mejores que indicaste.

### Comparaciones disponibles

Cada vídeo muestra **DNG original / Resolve / prototipo de solo traslación**, con cadencia diagnóstica de 18 fps y sin audio. No iguala el color ni el contraste: la representación verde del DNG es un auxiliar de análisis, mientras que el MOV ya está revelado y procesado. No usar estas vistas para comparar calidad tonal.

- 00:23, comparación de vídeo (resultado local no distribuido: `results/resolve_comparison/case_00414/comparison.mp4`) y trayectoria angular (resultado local no distribuido: `results/resolve_comparison/case_00414/scene_rotation.png`).
- 00:47, comparación de vídeo (resultado local no distribuido: `results/resolve_comparison/case_00846/comparison.mp4`).
- 02:20, comparación de vídeo (resultado local no distribuido: `results/resolve_comparison/case_02520/comparison.mp4`) y trayectoria angular (resultado local no distribuido: `results/resolve_comparison/case_02520/scene_rotation.png`).
- 10:05, comparación de vídeo (resultado local no distribuido: `results/resolve_comparison/case_10890/comparison.mp4`).
- 13:56, comparación de vídeo (resultado local no distribuido: `results/resolve_comparison/case_15048/comparison.mp4`).

El prototipo acepta respectivamente 36, 36, 15, 36 y 35 fotogramas por ventana. Los rechazados se muestran sin corregir y con REVISAR. La ausencia de rotación añadida no soluciona sus saltos de traslación pendientes.

## Qué indica sobre la causa

La evidencia es compatible con una estimación angular demasiado sensible a una referencia pequeña o variable. Una perforación dañada, un borde no paralelo, el contraste o una zona de seguimiento que capture detalles cambiantes pueden alterar la orientación estimada sin justificar que gire todo el cuadro. **El MOV no contiene la configuración del Planar Tracker, por lo que no permite atribuir el problema a un parámetro concreto ni confirmar qué parte de la perforación produjo cada giro.**

Se ensayó también un ajuste subpíxel independiente de los dos lados rectos de la perforación. Solo hubo 20 observaciones válidas en común de 180; en muchos casos ambos lados discrepan. Sus resultados no bastan para certificar orientación física, y en algunos subconjuntos incluso sugieren menor dispersión tras Resolve. Se conservaron estos resultados y el fallo de cobertura en `physical_rotation_summary.json`; no se seleccionó únicamente la evidencia favorable al prototipo.

La evidencia más sólida de esta ronda es el aumento de oscilaciones de una región amplia de la imagen frente al mismo material de origen. La causa interna exacta del seguimiento permanece como hipótesis.

## Decisión para el prototipo

Mantener **traslación como corrección automática inicial**. No añadir rotación porque una única perforación parezca cambiar de orientación. Una futura corrección angular debe exigir referencias separadas espacialmente y concordancia verificable; cuando no exista esa evidencia, conservar la orientación o marcar revisión.

El modo actual conserva la trayectoria angular de los DNG por construcción; corrige únicamente X/Y cuando la detección es válida. Esto evita el defecto angular añadido observado aquí, pero no corrige una eventual inclinación física real. El objetivo sigue siendo preservar el movimiento cinematográfico, no inmovilizar la escena.

La siguiente mejora prioritaria es recuperar la traslación en material claro y perforaciones difíciles, especialmente 02520–02555, sin introducir un modelo geométrico más flexible. Después conviene extender el muestreo y seleccionar controles realmente estables, y revisar el proyecto de Resolve si se desea identificar el ajuste responsable.

## Reproducción y verificaciones

Desde `digitalizadora`, con el entorno existente:

```powershell
.\estabilizacion\.venv\Scripts\python.exe .\estabilizacion\inspeccionar_resolve.py
.\estabilizacion\.venv\Scripts\python.exe .\estabilizacion\comparar_resolve.py
.\estabilizacion\.venv\Scripts\python.exe .\estabilizacion\casos_resolve.py
.\estabilizacion\.venv\Scripts\python.exe .\estabilizacion\verificar_rotacion_fisica.py
.\estabilizacion\.venv\Scripts\python.exe .\estabilizacion\comparar_rotacion_escena.py
.\estabilizacion\.venv\Scripts\python.exe -m unittest discover -s estabilizacion -p 'test_*.py' -v
```

Los dos últimos análisis reutilizan sus JSON por ventana si existen; para cambiar sus parámetros usar un directorio de resultados nuevo o retirar únicamente sus resultados auxiliares. No reinterpretar una caché anterior como una nueva ejecución con parámetros diferentes.

Cinco pruebas automatizadas pasan, incluidas rotaciones sintéticas conocidas y ausencia de referencia. Los archivos de resumen y las medidas por fotograma se conservan en `results/resolve_comparison/`. Ningún proceso escribió sobre las fuentes. No se recalculó un hash completo del MOV de 145 GB.
