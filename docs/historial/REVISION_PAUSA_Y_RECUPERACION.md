# Revisión, pausa y recuperación de bisagra

## Recuperación del fallo de NVENC

El trabajo del Escritorio `20261110-112011-672600` guardó **8.224 medidas de 19.840**, con **8.178 matrices aceptadas**. FFmpeg quedó esperando al cerrar `preview_parts/000256.mp4`; el registro de error está vacío. Esto confirma un bloqueo del codificador de la comparación, sin información suficiente para atribuirlo al controlador, memoria u otra causa concreta.

Se creó esta copia dentro del proyecto:

```
<CARPETA_DEL_PROYECTO>\results\recovery_20261110_112011
```

La copia está **pausada**, no se lanzó automáticamente el resto de la bobina. Se comprobaron ocho medidas distribuidas con el motor actual antes de migrar y todas las filas copiadas coinciden con las originales. Los hashes de los bloques y del `run.json` del Escritorio permanecieron idénticos. `recovery_report.json` registra esa comprobación. Se conservaron las **46 detecciones sin matriz válida** y se muestran además **122 avisos de salto entre cuadros que sí tienen matriz**; son categorías distintas, no 168 fallos de tracking.

Para continuar:

1. Cierra la aplicación antigua y abre de nuevo **Abrir bisagra.vbs** para cargar esta versión.
2. Pulsa **Abrir análisis en curso o interrumpido…** y selecciona la carpeta de recuperación indicada arriba.
3. Usa **Continuar tracking**. Reutiliza las 8.224 medidas y calcula las **11.616 restantes** con la misma calibración. La comparación queda pendiente tras el fallo de NVENC; no es necesaria para exportar matrices ni para seguir midiendo.
4. Si quieres trabajar con el avance antes de continuar, pulsa **Exportar avance…**. La app congela el tramo medido en otra carpeta; no lo presenta como una bobina terminada. Si hubiera dos tramos separados por cuadros aún sin medir, ofrece sus nombres e intervalos para elegir, sin adivinar números.

Un nuevo intento aislado del bloque 256, usando sus 32 originales y matrices guardadas, codificó y decodificó correctamente a 18 fps. No reproduce una sesión larga de cientos de bloques, por lo que no certifica que la causa del bloqueo haya desaparecido. El registro está en `encoder_probe/probe.json`.

## Qué hacer con los cuadros pendientes

Actualización del 11 de noviembre: reinicia bisagra para cargar la revisión por tramos. Cada fila de la tabla principal es un **tramo de varios originales**, no una decisión conjunta. Pulsa su contador de pendientes: la ventana muestra los límites del tramo y una lista con los nombres exactos de los cuadros pendientes, los ya resueltos y el cuadro seleccionado. Los cuadros aceptados automáticamente sin avisos no se añaden a esa lista salvo que los selecciones expresamente. Puedes consultar un cuadro concreto del tramo mediante su índice e **Ir**.

Encima de las imágenes se indica el estado del cuadro actual: **PENDIENTE**, **VALIDADO**, **RESUELTO** o **ACEPTADO AUTOMÁTICAMENTE**. Este último no significa que una persona lo haya validado. Al guardar una decisión la fila permanece en la lista, cambia de color y disminuye el contador. La opción **Avanzar al siguiente pendiente después de guardar** está activada inicialmente; puedes desactivarla para permanecer en el cuadro. **Anterior/Siguiente de la lista** también permiten volver a cuadros ya resueltos, sin saltar a otro tramo. Cuando no quedan pendientes aparece **REVISIÓN TERMINADA**, se desactiva el salto al siguiente pendiente y se informa por separado si quedan pendientes en otros tramos. En un análisis incompleto pueden aparecer más al continuar el tracking. **Revisar pendientes…** en la ventana principal abre la lista del análisis guardado completo.

Para aprobar una corrección existente pulsa **Validar estimación**. Si modificas X/Y, giro o arrastras, aparece **AJUSTE SIN GUARDAR · AÚN NO VALIDADO** y debes usar **Guardar ajuste y validar**. La estimación original no se aprueba mientras miras un ajuste distinto sin guardar. La ventana avisa antes de abandonar un ajuste sin guardar. Si no hay matriz válida, la aprobación permanece deshabilitada y se explican las alternativas en pantalla.

La columna ya no muestra números aislados: indica **«3 pendientes de 10 cuadros»**. Su ayuda distingue cuadros sin matriz de avisos con matriz. Al pulsar ese contador se abre el primer pendiente del tramo; también puedes usar **Siguiente problema** y **Revisar cuadro…**.

| Acción | Cuándo usarla | Efecto |
|---|---|---|
| Validar estimación | Existe una matriz y comprobaste que la perforación queda alineada | Registra aprobación visual y conserva exactamente la matriz estimada. No está habilitada si la estimación falló. |
| Guardar ajuste y validar | Puedes localizar la misma referencia física y corregir su posición | Arrastra la imagen derecha, o ajusta X/Y y giro. Guarda esa matriz aparte con motivo e historial. |
| Conservar sin estabilizar | Necesitas mantener ese original en su posición temporal | Lo entrega sin corrección de tracking; sí puede recibir el giro/recorte de salida elegido. No lo convierte en una detección válida. |
| Excluir de vídeo | El cuadro es irrecuperable y decides retirarlo | El vídeo exportado omite el cuadro y **se acorta**. El informe conserva el nombre y ordinal excluidos. |
| Quitar decisión | Quieres deshacer tu revisión | Recupera el estado automático original: puede volver a pendiente o a aceptado. El historial permanece. |

En la revisión, la izquierda muestra el original y la derecha la corrección con el perímetro de referencia en cian. Alinea **perforaciones o referencias físicas verificadas**, no personas, edificios ni movimiento de cámara. El campo de motivo permite explicar la decisión. **Siguiente pendiente** recorre los casos restantes.

Las decisiones viven en `analysis/review_decisions.json`, asociadas al hash del análisis y a cada fuente, con acción, motivo, matriz manual si corresponde y fecha UTC. Los `batch_*.json`, las estimaciones y los originales no se sobrescriben. El vídeo comparativo anterior sigue representando el análisis que se preparó; la vista individual y las exportaciones usan las decisiones actuales.

**Fusion:** un nodo Transform no puede cortar la duración de una secuencia. Si hay exclusiones, la exportación a Fusion se detiene con una explicación. Para mantener todos sus cuadros en Fusion elige **Conservar sin estabilizar**, o realiza los cortes en Resolve. Las correcciones manuales y aprobaciones sí se transfieren como matrices. No se retiman ni se desplazan silenciosamente los cuadros posteriores.

## Línea de tiempo y pausa

- Gris: aún no medido; verde: seguimiento aceptado.
- Amarillo: matriz válida con aviso temporal; rojo: falta una corrección válida.
- Azul: aprobación o corrección manual; naranja: conservar original; morado: excluido de vídeo por decisión explícita.

En una bobina larga varios cuadros comparten un píxel de pantalla. El color prioriza los pendientes; al pulsarlo se selecciona el cuadro responsable del indicador, no uno verde vecino. La ayuda muestra su índice y estado. Ningún salto grande se considera automáticamente irrecuperable ni se excluye por su cuenta.

**Pausar y guardar** termina el bloque en curso (hasta 32 cuadros) y sus operaciones pendientes, guarda el estado y libera las tareas. **Continuar tracking** calcula solo los cuadros aún sin guardar. **Detener** también conserva bloques completos; una interrupción a mitad de bloque puede requerir repetir ese bloque. **Continuar en una copia…** permite recuperar un trabajo con bloqueo residual sin escribir sobre el original.

La firma del estimador, la calibración y el inventario se comprueban al continuar. Un cambio incompatible se rechaza. Para importar trabajos nativos antiguos sin firma se verifica una muestra distribuida y se conserva la procedencia; esa comprobación acotada no es una certificación matemática de cualquier versión histórica. Las entregas parciales guardan el hash y cantidad seleccionada del trabajo padre y conservan sus ordinales.

## Codificación y recursos

La medición y el vídeo comparativo ahora tienen estados separados. Un fallo de codificación conserva las medidas y permite terminar el tracking; el estado muestra **vídeo pendiente**. Un vigilante puede interrumpir un FFmpeg bloqueado al escribir, finalizar o cancelar. **Preparar comparación en CPU…** es un reintento explícito con libx264 que usa las matrices existentes y vuelve a leer los originales solo para la vista, sin repetir la estimación.

En los análisis nuevos puedes desactivar **Preparar vídeo comparativo durante el análisis**. Esto elimina el renderizado y codificación de la vista, manteniendo el registro, sus umbrales, el diagnóstico de escena y las matrices. Es útil si la entrega principal será a Fusion. La estimación continúa en CPU; NVENC solo codifica vídeo. La instalación actual de OpenCV informa **0 dispositivos CUDA utilizables**.

Cambios medidos sin modificar los resultados geométricos:

- Se preparan una vez los gradientes de las plantillas y sus esquinas, reutilizados por los trabajadores.
- El renderizado/codificación de bloques se solapa con la medición siguiente, con cola acotada para limitar memoria.
- El panel informa cuadros/s, tiempo restante orientativo y proporciones de tiempo acumulado de tareas en lectura/preparación RAW, registro, diagnóstico y vista. Esas proporciones no equivalen a porcentajes de utilización de CPU/GPU.

Prueba con 96 imágenes de análisis en RAM, ocho tareas, mediana de tres ejecuciones: 0,940 s sin preparar plantillas; 0,830 s preparadas, con las mismas vistas; 0,366 s en modo solo tracking/diagnóstico. Son aproximadamente +13 % de rendimiento por preparación y una mejora adicional al separar la vista. **No incluye disco, lectura DNG ni codificación.**

Otra muestra de 24 DNG reales, sin vídeo, tardó 0,799 s; lectura y preparación RAW representaron alrededor del 82 % del tiempo acumulado de las tareas. La caché del sistema afecta esa muestra corta; no promete 30 cuadros/s durante una bobina completa ni identifica por sí sola si el límite es disco, descompresión o memoria. En todas esas comparaciones las decisiones y matrices fueron idénticas. Evidencia: `results/session_performance_benchmark.json` y `results/session_dng_performance.json`.

## Verificación y límites

Hay **52 pruebas automatizadas**. Cubren pausa/reanudación sin repetir cuadros guardados, exportación de un avance, bloqueo y cancelación del codificador, conservación del tracking cuando falla el vídeo, comparación en CPU sin estimación, historial de decisiones, avisos temporales durante una pausa sin alterar las medidas originales y exclusión con duración/mapeo verificados por FFprobe. Las pruebas Qt incluyen revisión acotada por tramo, final explícito, ajustes sin guardar y correspondencia entre nombre e imagen en lecturas asíncronas. La GUI también se comprobó con Qt: pausa → continuación → comparación CPU, sustitución de un vídeo cargado en Windows, arrastre manual y acciones de revisión. También se verificó que una columna densa de la línea de tiempo seleccione el cuadro problemático que determina su color.

Esto no demuestra superioridad cuantitativa sobre el planar tracker de Resolve. La comparación de referentes y las ideas aplicadas se documentan en [COMPARACION_REFERENTES.md](COMPARACION_REFERENTES.md).
