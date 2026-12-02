# Exportación desde bisagra nativo

## Uso

1. Abre `Abrir bisagra.vbs` y una prueba guardada. Pulsa **Rotación, recorte y exportación…**. También puedes usar **Exportar un análisis terminado…** y seleccionar directamente un análisis histórico completo: no necesita `comparison.mp4`.
2. Selecciona ProRes 4444, ProRes 422 HQ o H.264 (CPU o NVIDIA NVENC explícitamente). Indica la cadencia; admite `24000/1001`. La cadencia inicial procede del trabajo, o de 18 como valor editable si el análisis histórico no la registró.
3. Usa **Girar imagen**, siempre visible encima de la vista: botones de 90° a izquierda/derecha, deslizador y valor preciso en grados. **Restablecer 0°** elimina el giro adicional. En **Lienzo**, arrastra cualquiera de los cuatro bordes o las cuatro esquinas del recorte para ajustar su tamaño; arrastra dentro para moverlo y fuera para dibujar uno nuevo. El rectángulo y las dimensiones responden durante el gesto; la previsualización se recalcula al soltar. También puedes introducir izquierda, arriba, ancho y alto en píxeles. El panel izquierdo tiene desplazamiento vertical. **Salida final** muestra el resultado. Puedes cambiar el fotograma inspeccionado. Magenta señala zonas sin imagen en ese fotograma; el vídeo usa negro. La máscara de la vista es aproximada, no certifica todos los fotogramas del intervalo.
4. Usa **Guardar ajustes** para conservar el encuadre en `export_settings.json`, asociado al hash del análisis. No cambia los bloques de matrices ni los originales. Guardar es explícito; exportar también registra los ajustes utilizados en su propio informe.
5. Pulsa **Comprobar compatibilidad** y después **Exportar vídeo desde originales…**. Elige un archivo nuevo fuera de la carpeta de originales. No sobrescribe vídeos existentes. **Cancelar operación** detiene preparación, codificación o verificación y elimina el vídeo parcial.

La exportación abarca todos los fotogramas del análisis elegido, sin volver a estimarlos. Para una prueba corta usa un análisis de muestra. Los análisis incompletos, con huecos o con `step` distinto de 1 se rechazan. No se cambia la duración omitiendo cuadros problemáticos.

Por defecto un cuadro sin matriz aceptada bloquea la exportación. La alternativa **Conservar sin estabilizar (explícito)** mantiene ese original en su posición temporal y aplica únicamente el encuadre elegido. Su identidad geométrica de entrega no se escribe como estimación válida; el informe marca `stabilized: false`. No hay interpolación ni reutilización de la última matriz válida. La GUI ahora guarda sus decisiones por cuadro en `review_decisions.json`: aprobar, corregir manualmente, conservar o excluir. Excluir acorta el vídeo; un Transform de Fusion no puede eliminar esos tiempos y exige resolverlos antes. El formato CLI `overrides` sigue siendo independiente. Para trabajos incompletos, **Exportar avance** congela un tramo ya medido sin recalcularlo; véase [la guía de revisión y recuperación](REVISION_PAUSA_Y_RECUPERACION.md).

## Geometría

Se aplica `C @ R @ M`: estabilización origen→referencia, rotación adicional sobre el centro de la referencia, recorte y finalmente bordes negros derecho/inferior. X crece hacia la derecha e Y hacia abajo; el centro es `((W−1)/2, (H−1)/2)`. Un ángulo positivo gira visualmente en sentido antihorario. El recorte se expresa en el lienzo de referencia ya rotado, que conserva su tamaño original; no se amplía automáticamente para incluir las esquinas giradas.

Las tres operaciones se componen antes de un único remuestreo Lanczos4, sobre RGB lineal. El revelado Bayer ocurre antes. Los bordes añadidos son vacíos aunque existieran píxeles del original más allá del recorte. No se modifica la escala ni se realiza un redimensionado de salida. El redimensionado de la vista es solo diagnóstico.

## Color, profundidad y copia matriz

Se inspeccionó `00000.dng` de ambas capturas: Bayer de 4056 × 3040, almacenamiento de 12 bits, blanco 4095, negros 256, orientación 0 y píxeles cuadrados. Esto confirma esas muestras; no certifica la uniformidad física de todas las bobinas. Cada original se contrasta con tamaño y fecha registrados; cada DNG se vuelve a comprobar al revelarlo.

La ruta de entrega actual admite DNG Bayer RGB sin orientación pendiente y con píxeles cuadrados. Rechaza otras entradas para no asignarles un perfil por suposición. Flujo fijo y visible:

- LibRaw/rawpy, demosaico AHD, balance de cámara, sin balance automático ni brillo automático, salida RGB16 lineal con primarias sRGB (equivalentes a BT.709).
- Geometría lineal, limitación a [0,1], función de transferencia BT.709 y conversión explícita a YCbCr BT.709 de rango limitado.
- Etiquetas de primarias, transferencia, matriz, rango y relación de aspecto verificadas en la salida. Se usa `setparams`; en ProRes también `prores_metadata`, evitando depender únicamente de etiquetas del contenedor.

| Salida | Codificador probado | Entrada del codificador | Lectura de FFprobe |
|---|---|---|---|
| ProRes 4444 MOV, sin alfa | `prores_ks`, perfil 4 | `yuv444p10le`, 4:4:4, 10 bits | `yuv444p12le`, perfil 4444 |
| ProRes 422 HQ MOV | `prores_ks`, perfil 3 | `yuv422p10le`, 4:2:2, 10 bits | `yuv422p10le`, perfil HQ |
| H.264 MP4 CPU | `libx264` | `yuv420p`, 4:2:0, 8 bits | `yuv420p` |
| H.264 MP4 GPU | `h264_nvenc` | `yuv420p`, 4:2:0, 8 bits | `yuv420p` |

**ProRes 4444 es una opción candidata para copia matriz, no una certificación de preservación.** Esta compilación recibe YUV de 10 bits: que el decodificador declare 12 no recupera precisión descartada. Los 12 bits almacenados del sensor tampoco equivalen a 12 bits de precisión radiométrica medida. No se ha medido ENOB. El revelado y su limitación de gamut/altas luces reducen la flexibilidad del DNG; RGB16 intermedio en memoria no evita esa pérdida.

No hay calibración colorimétrica de cámara validada, conservación de mosaico RAW, inversión de negativos, restauración de exposición, perfil ICC, audio, código de tiempo de procedencia ni traslado completo de metadatos DNG. No se presenta esta ruta como un flujo de copia matriz con gestión de color completa. Conserva los DNG. Ningún TIFF ni otra secuencia intermedia es obligatorio: RGB16 viaja directamente por tubería a FFmpeg.

ProRes y el registro geométrico usan CPU. La opción NVENC codifica únicamente H.264; no hay cambio automático de codificador cuando falla.

## Validación y evidencia

La exportación prepara hasta cuatro fotogramas en paralelo, con un límite automático según CPU y memoria disponible. Cada DNG se abre una sola vez para validarlo y revelarlo. La conversión de color reutiliza buffers, y el vídeo pasa una sola decodificación completa que verifica también la cantidad de cuadros. El progreso muestra fps reales y tiempo restante; el informe del vídeo guarda tiempos de preparación, escritura al codificador, cierre y verificación bajo `performance`.

Medición local del 25 de noviembre de 2026: en una muestra de ocho fotogramas DNG con el encuadre del trabajo `20261125-132558-715800`, ProRes 422 HQ pasó de 9,27 a 3,95 segundos (2,34×). Los hashes de todos los cuadros ProRes decodificados coincidieron. Es una comparación entre versiones de bisagra sobre una muestra corta; no mide Resolve ni garantiza ese factor en una bobina completa. Los resultados están en `results/export_performance_20261125/export_benchmark.json` y `format_validation.json`.

En **Vídeo / encuadre**, **Reproducir / Pausar** prepara y reproduce en **Salida final** una vista en color con el giro, las inversiones, el recorte y la cadencia actuales. Por defecto usa 10 segundos desde el fotograma elegido; el selector también ofrece 30 segundos o la secuencia completa. La barra permite desplazarse. Los cuadros excluidos se omiten y el resto conserva la política de corrección elegida. Al cambiar el encuadre, la reproducción se pausa; vuelve a pulsar Reproducir para actualizarla. Las imágenes de color preparadas se reutilizan para acelerar los siguientes ajustes. **Cancelar operación** detiene la preparación.

Encima del lienzo están **Invertir horizontal** e **Invertir vertical**. Se pueden combinar y sus valores se guardan con el encuadre. La imagen se estabiliza, gira e invierte sobre los ejes del lienzo antes de aplicar el recorte; **Lienzo**, **Salida final** y el vídeo utilizan la misma composición geométrica.

**Añadir margen negro a la derecha/abajo** añade espacio después del recorte: no elimina píxeles de la imagen. Ese espacio aparece magenta en la vista y negro al exportar. Usa 0 o **Quitar márgenes añadidos** para eliminarlo. Para recortar abajo, arrastra el borde inferior del rectángulo verde o reduce **Alto px**.

Antes de escribir los fotogramas se comprueban análisis completo, matrices, inventario, continuidad, dimensiones, recorte, cadencia racional y herramientas. Se ejecuta una codificación sintética de un cuadro **con las dimensiones, cadencia, formato de píxel, códec, contenedor y etiquetas solicitados**, seguida de inspección y decodificación. El formato de píxel de salida es estricto; no se acepta una sustitución automática.

No se impone una regla universal de dimensiones pares. Con FFmpeg **9.0.2-full_build-www.gyan.dev**, instalado en este equipo, la prueba 321 × 241 pasó en ambos ProRes y en NVENC; `libx264` 4:2:0 la rechazó. Para este último, añadir explícitamente un píxel derecho y uno inferior produjo 322 × 242 válido. Esto no promete que todos los reproductores admitan vídeo impar; solo verifica la combinación local. El usuario decide si añade bordes o modifica el recorte.

Al terminar se revisan resolución, códec/perfil, formato de píxel, submuestreo, fps, cantidad de cuadros, píxeles cuadrados y etiquetas BT.709. Se decodifica **todo** con `-xerror -err_detect explode`. Solo se publica el nombre final si ambas verificaciones pasan. Su informe `<video>.json` contiene ajustes, correspondencia de cuadros, versión FFmpeg, comando y resultados de FFprobe. No certifica la calidad visual, el error real del registro ni la reproducción en todos los programas.

Validación del 10 de noviembre de 2026: `results/desktop_export_validation_20261110_094418/validation.json`. Se usaron tres cuadros consecutivos aceptados por captura, copiando sus medidas a muestras delimitadas con referencia al hash del análisis padre, sin repetir registro:

| Caso | Dimensiones | FPS | Cuadros | Resultado |
|---|---:|---:|---:|---|
| ProRes 4444, giro +0,7° | 4056 × 3040 | 18 | 3 | FFprobe + decodificación completa |
| ProRes 422 HQ, giro −1,2° y recorte impar | 321 × 241 | 18 | 3 | FFprobe + decodificación completa |
| H.264 CPU, recorte + bordes explícitos | 322 × 242 | 24000/1001 | 3 | FFprobe + decodificación completa |
| H.264 NVENC, tamaño original | 4056 × 3040 | 18 | 3 | FFprobe + decodificación completa |

Hashes SHA-256 de los seis DNG utilizados y de los análisis padre idénticos antes/después. `compatibility_and_cancel.json` registra la prueba impar y la cancelación tras el primer cuadro, sin archivo final ni parcial residual. `verificar_exportaciones_escritorio.py` permite repetir estas pruebas solo cuando haya un cambio que lo justifique.

Hay **32 pruebas automatizadas**; siete nuevas cubren composición, centros de píxel, rechazos explícitos, matrices inválidas, FPS racionales, recorte, relleno negro, fuentes cambiadas, cancelación previa, ajuste rígido candidato Fusion y guardado aislado de análisis históricos. La GUI se instanció con Qt fuera de pantalla, se generó la vista desde un DNG, se cambiaron giro y recorte y se inspeccionaron capturas; no se midió aquí una bobina completa ni interacción manual prolongada.

Referencias oficiales: [codificadores FFmpeg](https://ffmpeg.org/ffmpeg-codecs.html#ProRes), [scale y parámetros de color](https://ffmpeg.org/ffmpeg-filters.html#scale), [metadatos ProRes](https://ffmpeg.org/ffmpeg-bitstream-filters.html#prores_005fmetadata). Los requisitos concretos se contrastan además con la ayuda y las codificaciones de la instalación local.

La prueba de transferencia de matrices a Resolve se documenta por separado en [RESOLVE_INTEROPERABILIDAD.md](RESOLVE_INTEROPERABILIDAD.md).
