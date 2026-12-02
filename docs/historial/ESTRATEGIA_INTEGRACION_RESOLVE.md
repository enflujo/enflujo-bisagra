# Revisión de estrategia de integración con Resolve

11 de noviembre de 2026. Revisión de arquitectura, sin instalar plugins, ejecutar nuevos importadores ni modificar la composición del usuario.

## Objetivo y estado real

Conservar las secuencias originales en Resolve, con sus controles de revelado disponibles, y aplicar dentro de Resolve las correcciones calculadas por bisagra. Edición, color y entrega final continúan allí. Un vídeo estabilizado exportado por bisagra no satisface ese objetivo como flujo principal.

El log nativo confirma que terminaron de cargarse 8.896 cuadros y que las muestras de parámetros consultadas coincidían al finalizar cada lote. No prueba que todos los píxeles renderizados coincidan ni que el proyecto resulte editable. El usuario informa interfaz casi bloqueada y reproducción inviable después de la importación. **La ruta actual de XYPath y curvas densas no se considera validada para producción.** La carga por bloques resuelve control/diagnóstico de importación; no disminuye el número final de claves ni garantiza eficiencia de reproducción.

## Evidencia disponible

- La exportación contiene 26.688 claves: 8.896 por cada eje y por giro. Todos los valores de giro son cero; en esta exportación esa curva puede representarse exactamente con un valor constante. No se ha aplicado esa modificación.
- Los originales son 4.056 × 3.040. El tamaño medio de archivo en la exportación es 18,496 MB: a 18 cuadros/s, recorrer originales nuevos representa unos 333 MB/s de contenido de archivos, antes de considerar cachés, decodificación y procesamiento. Es una cuenta de tamaños, no una medición de disco ni una demostración del cuello de botella.
- El registro de importación permite comprobar valores de parámetros, pero no identifica cuánto tiempo consumen el editor de curvas, controles del visor, evaluación de modificadores, lectura DNG o transformación de imagen.
- Las pruebas automatizadas existentes validan lógica y datos; no sustituyen medidas de respuesta de la interfaz ni reproducción dentro de Resolve.

## Diagnóstico mínimo antes de desarrollar

En una copia desechable del timeline/proyecto, con la misma fuente, sección, color y resolución, comparar:

| Caso | Qué debe contener | Qué permite distinguir |
|---|---|---|
| A | Secuencia original sin la composición con curvas densas | Coste de fuente, revelado y cadena común. Bypass del Transform por sí solo no elimina el coste de interfaz de las curvas que siguen en la composición. |
| B | Original + un Transform fijo | Sobrecoste del procesamiento geométrico de imagen en Fusion. |
| C | Original + correcciones actuales, con curvas/controles visuales cerrados y nodo sin seleccionar | Sobrecoste de evaluación de datos y geometría sin pedir el dibujo de todos sus controles. |
| D | Caso C con nodo seleccionado y editores/controles visibles | Coste adicional de representar e interactuar con animación densa. |

Registrar respuesta de interfaz en pausa, cuadros/s de reproducción, búsqueda a cuadros separados, RAM/VRAM y actividad de CPU/GPU/disco. Repetir en resolución de trabajo completa y reducida, distinguiendo primera lectura y caché caliente. No atribuir la causa a un componente por un único porcentaje global ni mezclar cambios de códec, grado, resolución y datos en una sola comparación.

Si A ya reproduce mal, sustituir curvas no resuelve la lectura/revelado. Si B introduce casi toda la pérdida, hay que estudiar la ruta de procesamiento de imagen. Si C empeora fuertemente respecto a B, se justifica cambiar la representación de matrices. Si D deteriora sobre todo la interfaz en pausa, estudiar primero los controles visuales antes de reemplazar el motor completo. No se ejecutó todavía esta comparación.

## Alternativas

| Ruta | Mantiene originales | Ventaja posible | Límite / verificación necesaria |
|---|---|---|---|
| Curvas nativas por planos/tramos cortos | Sí | Menos animación activa por composición y sin plugin propio | Conserva claves densas; puede complicar el conformado. Verificar offsets, cortes, referencia fija y coste agregado. No cortar la bobina arbitrariamente solo para ocultar el problema. |
| Representación nativa sin controles espaciales densos | Sí | Puede reducir carga del visor sin una instalación adicional | Es una hipótesis para comparar si el diagnóstico señala XYPath/controles; no está implementada ni medida. |
| Modificador Fuse que consulta una tabla de matrices | Sí | Evita representar todos los cuadros como claves editables; puede suministrar valores a una transformación nativa | Candidato preferido para una prueba mínima si el cuello es la representación de curvas. Requiere probar instalación, evaluación, caché, aleatoriedad de acceso, conformado y portabilidad. No hay garantía de mayor velocidad. |
| Efecto OpenFX propio que lee matrices | Sí | Integración de efecto dentro de Resolve y posible ruta de procesamiento GPU propia | Mayor coste de desarrollo/mantenimiento. La aceleración no aparece automáticamente por usar OFX. Reservar si las pruebas justifican ir más allá de un modificador. |
| Vídeo estabilizado externo | No mantiene el original como entrada editable de ese clip | Ruta independiente ya disponible | No es la estrategia principal solicitada; no sustituye este trabajo de integración. |

Importar mediante otro contenedor, por ejemplo `.setting` en vez de Lua, no reduce por sí solo las claves que finalmente evalúa la composición. Tampoco dar los mismos datos a un Tracker nativo demuestra mejor rendimiento: hay que verificar su almacenamiento, geometría y coste antes de prometerlo.

## Candidato: datos por cuadro, geometría nativa

El [SDK oficial Fuse de Blackmagic](https://documents.blackmagicdesign.com/UserManuals/Fusion_Fuse_SDK.pdf), apartado de tipos de plugin, documenta modificadores numéricos como alternativa a splines de animación. Es una capacidad documentada; su uso concreto para bisagra todavía requiere prototipo y medición.

Arquitectura candidata:

```mermaid
flowchart LR
    D[Archivo de matrices bisagra] --> L[Modificador: consulta por cuadro]
    L --> T[Transform nativo de Fusion]
    M[Originales en Resolve] --> T
    T --> O[MediaOut]
```

La tabla se cargaría y validaría fuera del camino repetido de cada cuadro, con una caché inmutable por archivo/versión y consultas indexadas. La caché debe funcionar con peticiones concurrentes, reproducción inversa y saltos arbitrarios; no depender de que el usuario reproduzca desde cero. No se leería y parsearía el archivo entero por cada petición. Un nodo estable suministraría centro/giro, manteniendo el procesamiento de imagen en la herramienta nativa si la conexión de tipos lo permite. El reparto exacto entre salidas Number/Point y controles se valida en la prueba; no se presupone un contrato no comprobado.

La transformación seguiría costando procesamiento de imagen. El modificador solo pretende retirar la carga de representar miles de claves; no promete acelerar DNG ni convertir automáticamente el procesamiento a GPU. También requeriría distribuir el plugin y su archivo de datos con el proyecto.

## Criterios para aceptar una ruta

1. Parámetros y render coinciden con las matrices de referencia en cuadros de prueba, incluidos desplazamientos grandes, giros y bordes. Mantener idénticas matrices y misma fuente en la comparación.
2. Offset de original, recortes de timeline, referencia, FPS y cambios de velocidad tienen un contrato explícito. Un archivo de una secuencia no puede aplicarse silenciosamente a otra.
3. Sin aproximación ni suavizado temporal implícito. No se eliminan claves simplemente dejando una cada N cuadros. Toda compresión futura requeriría un error máximo medido en píxeles originales, incluyendo su efecto en bordes por rotación.
4. RAM/VRAM y respuesta de interfaz no se degradan con la duración de modo que impidan editar; prueba corta, la muestra actual de 8.896 y después la secuencia completa de 19.840.
5. Guardar/abrir proyecto, cambios de revelado RAW, reproducción inversa, salto de cuadros, render y traslado del proyecto conservan la corrección o informan datos ausentes claramente.

El uso opcional de caché de Resolve para reproducción no cambia cuál es la fuente del proyecto. No sustituye una ruta interactiva sana ni demuestra la fidelidad RAW de una exportación. Hay que comprobar ajustes de render y regeneración de caché al cambiar el revelado. No se generaron proxies ni cachés durante esta revisión.

## Decisión de trabajo

**Investigación posterior del mismo día:** se localizaron un precedente explícito de Mocha→Tracker y el formato matricial de PlanarTransform documentado por Blackmagic, más composiciones públicas con su serialización. La prioridad se actualiza a inspeccionar primero ese contrato nativo y su conversión geométrica; el modificador Fuse queda como alternativa. Véase [INVESTIGACION_TRACKING_NATIVO_FUSION.md](INVESTIGACION_TRACKING_NATIVO_FUSION.md). Esta actualización no equivale a haber comprobado rendimiento ni a disponer ya de un exportador PlanarTransform.

**Actualización tras la prueba visual:** el usuario informa estabilización con PlanarTransform Inverse y con Control en la muestra de 32 cuadros; Direct no estabiliza. Se preparó la prueba completa Inverse de 19.840 cuadros con los mismos datos y decisiones, una curva nativa y carga externa por bloques. Compila con Lua de Fusion y completa el modelo de importación con verificaciones de integridad/reanudación, sin retener deshacer por bloque. Falta medir su importación, reproducción y render en el proyecto real. Véase `results/entrega_fusion_20261111/planar_completa_inverse/LEEME.md`.

Mantener Transform como referencia de geometría y comparar esta ruta nativa antes de desarrollar Fuse/OpenFX. No reducir claves ni aproximar correcciones para conseguir una mejora aparente de fluidez.
