# bisagra: preparación para publicación

11 de noviembre de 2026. Candidato local `0.3.1.dev1`; el motor de estimación mantiene su versión y sus firmas de compatibilidad. No se ha publicado ni instalado nada en Resolve. Esta entrega mejora el prototipo, pero todavía no se considera una versión pública terminada.

## Decisión sobre Python, C++ y Rust

Conservar Python para proyecto, interfaz y coordinación durante esta etapa. Qt dibuja la interfaz y OpenCV ejecuta las operaciones de imagen en bibliotecas nativas; rawpy es un envoltorio de LibRaw. Reescribir la aplicación completa antes de separar lectura, render y entrada del usuario no elimina la necesidad de revelar un RAW ni el coste de mover imágenes completas. [rawpy](https://github.com/letmaik/rawpy), [Qt Graphics View](https://doc.qt.io/qt-6/qgraphicsview.html).

La pasada completa guardada atribuye 14.789,79 segundos acumulados de trabajadores a lectura/preparación, 204,97 a registro y 157,82 a diagnóstico. La lectura representa aproximadamente el 97,6 % de esas etapas registradas. Son tiempos sumados entre trabajadores, no porcentajes de CPU ni del tiempo total del usuario. La pasada tenía un fallo de vídeo; tampoco representa una medición limpia de todas las etapas.

La medición local de una imagen de 4056×3040 dio:

| Operación | Ruta anterior | Ruta nueva |
|---|---:|---:|
| Revelar para la vista | 575 ms | 185 ms, resolución reducida |
| Transformar un lienzo | 489 ms | 2,8 ms |
| Recuperar vista ya revelada | se repetía el revelado | 0,44 ms |

Resultados en `results/publicacion/preview_benchmark.json`. Una muestra, caché del sistema sin controlar: no demuestra una tasa de tracking, latencia p95 ni reproducción garantizada. Antes se generaban dos vistas grandes por actualización; ahora ambas se remuestrean a tamaño de pantalla.

Las pruebas de lectura con varios trabajadores no dieron un resultado estable. Algunas llamadas posteriores a LibRaw tardaron decenas de segundos. Una lectura aislada con `OMP_NUM_THREADS=1` tardó unos 152 ms, pero otras llamadas con ese mismo límite también se retrasaron. No se ha cambiado globalmente OpenMP ni el número recomendado de trabajadores basándose en ese ensayo. `results/publicacion/raw_reader_observations.json` conserva las observaciones y los límites.

El siguiente componente que aislar es el decodificador: proceso separado, límite de memoria, prioridad para el cuadro solicitado y descarte/cancelación de solicitudes antiguas. Esa separación también permite sustituir el lector por C++/Rust si un perfil reproducible lo justifica. No se necesita trasladar toda la aplicación para hacerlo. CUDA debe evaluarse por etapa y contando transferencias CPU/GPU; NVENC acelera codificación, no convierte el registro actual en tracking de GPU.

## Cambios implementados

- Revisión y encuadre/exportación se abren dentro de la ventana principal. La barra superior separa Fuente/tracking, Revisión, Exportar tracking y Vídeo/encuadre. Recuperación y operaciones históricas están en Herramientas; el lateral separa Fuente de Procesamiento.
- Nuevo/Abrir/Guardar proyecto, con Ctrl+N/O/S y archivo `.bisagra`. Guarda configuración y enlace al trabajo; no duplica los DNG ni sustituye las medidas. Guardar desde encuadre también guarda los ajustes de exportación. Las revisiones se guardan al validar; guardar proyecto no aprueba un ajuste pendiente.
- Previsualización de color reducida, caché en RAM de hasta 128 MiB para arrays de vista y transformaciones a tamaño de pantalla. Controles activos durante la lectura, una solicitud en curso y solo la última pendiente; los resultados antiguos se descartan. El presupuesto no incluye toda la memoria de la aplicación ni las asignaciones temporales de LibRaw.
- Arrastrar en revisión actualiza una transformación de dibujo de Qt. El original, la curva cian y la tabla de decisiones se reutilizan. No se vuelve a ejecutar Lanczos, Canny ni se reconstruye la lista por cada movimiento. Rueda para ampliar y botón central para desplazar la vista; esto no añade detalle que no tenga la imagen de análisis.
- Vistas comparativas por cuadro durante nuevos trabajos, independientes del MP4. Caché JPEG regenerable en `.preview_cache`, presupuesto suave de 512 MiB comprobado periódicamente. La geometría guardada y la salida final no usan esos JPEG. Cambiar la fuente, la matriz o el estado invalida la reutilización; los originales se comprueban antes de mostrar la caché.
- El visor principal navega por índices de cuadro, aplica las decisiones actuales y permite reproducir cuadros medidos sin esperar un MP4 completo. Una lectura fría lenta puede reducir la cadencia efectiva: no se garantiza tiempo real todavía. La barra temporal conserva su dibujo de estados y solo redibuja el cursor mientras se reproduce.
- El MP4 comparativo adicional está desactivado por defecto en nuevos trabajos. Sigue disponible como operación opcional. Evita imponer miles de sesiones NVENC y su concatenación a quien solo necesita tracking.
- Pausa guarda un bloque parcial al terminar el resultado actual. Reanudar conserva las medidas confirmadas. Hay que esperar a las llamadas nativas y tareas ya enviadas; no se promete detener una descompresión en mitad de su llamada. Un trabajo parcial se exporta mediante una copia congelada del tramo medido.
- Exportación de tracking independiente: PlanarTransform, Transform, JSON y CSV. JSON/CSV conservan estados y ausencia de matriz; no convierten un pendiente en aprobado. Fusion rechaza exclusiones que cortarían tiempo porque el nodo solo transforma imagen.
- Importador gráfico Lua con Importar/Reanudar/Pausar. Programa un bloque por evento de interfaz y continúa automáticamente; no requiere repetir `fp:run()`. Conserva el checkpoint del importador y deja la conexión del nodo bajo control del usuario.
- Se incluyen las plantillas Lua en el paquete Python. El manifiesto de distribución excluye originales/resultados, entornos, cachés y bytecode.

La previsualización de color es orientativa: utiliza revelado reducido y filtra después de convertir a la vista de 8 bits. La exportación final conserva su ruta de revelado y geometría en resolución original. No cambió el algoritmo de tracking, sus umbrales ni las decisiones existentes. No se recalculó la secuencia completa del usuario.

## Abrir el trabajo actual y probar el flujo

1. Reiniciar bisagra con el lanzador habitual después de guardar cualquier operación abierta.
2. Abrir proyecto → `proyectos/EF_26_00030-EF_26_00031.bisagra`, preparado para el trabajo completo original. Ese trabajo tiene revisiones más recientes que la entrega congelada. Como alternativa, Herramientas → Abrir trabajo anterior → `results/recovery_20261110_112011`.
3. Guardar proyecto para actualizar la configuración. Desde entonces abrir ese archivo para retomar. El archivo enlaza la carpeta del trabajo: no moverla o borrarla como si fuera una caché.
4. Revisión: alinear, ampliar si hace falta y usar Validar estimación o Guardar ajuste y validar. Volver a Fuente/tracking o ir a Exportar tracking desde la misma barra.
5. Exportar tracking: seleccionar formato y política para cuadros sin matriz válida. El ajuste de cadencia está en la vista/vídeo, no en esta entrega.

El proyecto aún usa rutas absolutas. Reubicar originales, empaquetar un proyecto portátil, migraciones entre versiones y avisos completos de cambios sin guardar requieren otra etapa. No se presenta ese formato inicial como una biblioteca de proyectos terminada.

## Importar en Fusion sin comandos repetidos

Cada paquete nuevo de Fusion incluye `bisagra Importar.lua`, con la ruta al cargador preseleccionada. Puede guardarse como script de menú, una sola vez, mediante el botón del panel de tracking. En Windows, la ruta habitual del usuario es `%APPDATA%\Blackmagic Design\DaVinci Resolve\Support\Fusion\Scripts\Comp`; debe comprobarse el Path Map de Scripts de la instalación concreta. No se escribió en esa carpeta durante este trabajo.

Desde el menú Scripts de Fusion, abrir bisagra Importar, elegir el `cargar_…lua` del paquete y pulsar Importar/reanudar. La ventana muestra avance y permite pausar entre bloques. Si una llamada nativa se atasca no puede interrumpirse desde esa misma cola de eventos. Al terminar, conectar el nuevo nodo, sustituyendo el bisagra anterior. No se conecta automáticamente a una composición que puede contener montaje o color del usuario.

El panel depende de UIManager. La documentación instalada de Blackmagic en `Support/Developer/Workflow Integrations/README.txt` describe UIDispatcher, QueueEvent y los controles empleados. La edición de Resolve puede limitar su disponibilidad: falta verificar Studio/Free y ofrecer una ruta de importación nativa sin esa dependencia antes de publicar soporte general. El intérprete de Fusion compiló el script y el modelo de eventos verificó carga automática, pausa y reanudación; la ventana real no fue probada en Resolve en esta etapa.

Para la entrega existente se añadió el mismo lanzador en `results/entrega_fusion_20261111/planar_completa_inverse`. Los datos matriciales permanecen iguales. El cargador expone ahora su total para que el panel pueda informar avance.

En una entrega parcial, aplicar el nodo solo al intervalo exportado. Los nodos pueden prolongar la primera/última clave fuera de ese intervalo; resolver automáticamente ese ámbito es otro requisito antes de publicar exportación parcial general. La interfaz lo indica.

## Contrato de identidad y tiempo

La identidad canónica es fuente + archivo + índice original. La matriz corrige esa imagen hacia una referencia física, en centros de píxel originales. No se almacena como «corrección del segundo 3,2». El FPS de reproducción no participa en el cálculo del tracking.

| Situación | Correspondencia necesaria |
|---|---|
| Secuencia interpretada a 18 o 24, un original por cuadro de composición | Mismas matrices, mismos índices; cambia la duración. |
| Preferencia Frame Format de Fusion a 24 pero secuencia/timeline a 18 | Esa preferencia por sí sola no prueba desajuste. No convertir ni bloquear por ese número aislado. |
| Clip recortado, composición que empieza en otro número | Ajustar offset de originales con metadatos del clip y comprobar extremos. |
| Conversión que repite o descarta originales para conservar duración | Aplicar la matriz del original realmente mostrado; repeticiones reutilizan su corrección y los omitidos no se inventan. |
| Velocidad variable, reversa o congelado | Seguir el mapa real hacia índices de fuente; una proporción fija de FPS no basta. |
| Optical Flow o mezcla temporal de dos imágenes | Ya no hay un único original que identifique esa imagen sintetizada. Preferir estabilizar en dominio de fuente antes de interpolar, verificando el orden real de operaciones del host. |

Si el adaptador necesita tasas para convertir tiempo, usar racionales exactos como 30000/1001. Pero los FPS no identifican por sí solos el fotograma elegido por el editor. No adivinar redondeo, interpolación ni offset.

La ruta actual de Fusion comprueba fuente y geometría y admite el contrato 1:1 del clip original completo. Eliminar una prohibición de FPS no convierte esa ruta en soporte de todos los retimes. Antes de ofrecer detección transparente hay que validar secuencias numeradas conocidas en Resolve, a 18/24/24000/1001/30000/1001, con recorte, duplicación, descarte, reversa y velocidad variable. La interfaz normal solo debería pedir elegir fuente/clip; los detalles temporales se mostrarían cuando exista una ambigüedad concreta.

## Qué tomamos de los referentes

La auditoría previa conserva revisiones fijadas en `COMPARACION_REFERENTES.md`; se revisó de nuevo su documentación pública para esta decisión. No se copió implementación ni se hizo benchmark de calidad contra ellos.

- [AfterScan](https://github.com/jareff-g/AfterScan): lista de errores, corrección de excepciones y persistencia de trabajo. Lo útil es hacer visible el estado y reducir el coste de revisar, no solo aumentar aceptación automática.
- [PerfPan](https://github.com/arnean/PerfPan): referencia global y correcciones por cuadro mediante hintfile, integradas con un host Avisynth que solicita imágenes. Orienta hacia evaluar matrices sobre originales bajo demanda.
- [Stabilo](https://github.com/rfonod/stabilo) y su [guía CUDA](https://github.com/rfonod/stabilo/blob/main/docs/cuda.md): separar referencia, estimación y aplicación; medir qué parte puede acelerarse y el coste de transferir datos. Su existencia como biblioteca Python también impide atribuir toda la lentitud al lenguaje de coordinación.
- [vid.stab](https://github.com/georgmartius/vid.stab): detección separada de aplicación con datos guardados y correspondencia inequívoca de cuadros.
- [Super8FilmScanner](https://github.com/stuartpittaway/Super8FilmScanner): calibración sobre el soporte y separación de captura, alineado y escritura; mantener calidad física y ajustes revisables.
- [darktable, caché de mipmaps](https://github.com/darktable-org/darktable/blob/master/src/common/mipmap_cache.c): otro referente relevante para RAW. Mantiene representaciones de varias resoluciones y caché en lugar de exigir una imagen completa para toda interacción. Orienta la siguiente etapa de vistas progresivas; no implica que se haya incorporado su código ni se haya comparado velocidad contra él.

No hay evidencia de que cualquiera de estos proyectos resuelva automáticamente nuestro contrato temporal completo de Resolve. Tampoco una cifra de aceptación demuestra menor error físico.

## Condiciones pendientes para una versión pública

1. Decodificador aislado, cancelación/prioridad y perfil reproducible de lecturas frías/calientes. Probar bobinas largas con límites de RAM/disco y varias máquinas. Objetivos propuestos: interacción caliente p95 <16 ms, salto a caché p95 <50 ms y lectura fría p95 <250 ms; todavía no certificados.
2. Gestión de proyecto: relocalización de fuentes, rutas portátiles, cambios sin guardar, guardado atómico durante fallos, migraciones y recuperación tras cierre forzado. Revisar diseño adaptable a pantallas pequeñas y accesibilidad.
3. Certificar importador gráfico dentro de Resolve, ediciones disponibles, carga completa, guardado/reapertura, correspondencia temporal, giros y bordes. Comparar RAM, tiempo de importación y reproducción con Transform y PlanarTransform.
4. Adaptador de tiempo comprobado contra el host y protección del ámbito de entregas parciales. No exponer modos de FPS que simulen resolver correspondencias desconocidas.
5. Instalador autónomo con Python/bibliotecas/FFmpeg incluidos o gestionados, avisos de dependencias y licencias, instalación limpia sin herramientas de desarrollo, desinstalación y paquete reproducible. El wheel/sdist local no es ese instalador.
6. Comparación independiente de precisión física, falsos registros y preservación del movimiento cinematográfico sobre muestras reservadas. Mantener tracking sin aproximación como condición de aceptación de optimizaciones.

Las pruebas automatizadas incluyen interacción real de Qt, descarte de previews obsoletos, caché con fuente cambiada, guardado de proyecto, exportación independiente de FPS, pausa parcial/reanudación sin reestimar medidas confirmadas y modelo de importador gráfico. El resultado final se guarda en `results/publicacion/verificacion.json`.
