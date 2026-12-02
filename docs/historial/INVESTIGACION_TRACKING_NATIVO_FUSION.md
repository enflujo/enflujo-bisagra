# Exportar tracking a nodos nativos de Fusion

Investigación del 11 de noviembre de 2026. Se revisaron documentación primaria, código de los proyectos y ejemplos de composición. No se instalaron plugins, importaron nodos ni modificó el proyecto del usuario.

## Resultado y prioridad revisada

Hay precedentes reales de separar tracking y aplicación sobre originales. La pista nativa más directa para bisagra es **PlanarTransform alimentado por una curva de matrices**, sin volver a calcular el seguimiento en Resolve. Esto merece investigarse antes de desarrollar el modificador Fuse propuesto en la revisión anterior. No se ha demostrado aún su rendimiento ni la escritura correcta de matrices en la instalación actual.

La transferencia a un Tracker ordinario, como hace Mocha, es otra ruta concreta. Gyroflow aporta un precedente de integración por plugin/archivo. Ninguna de estas evidencias demuestra que un nodo distinto elimine automáticamente la lentitud.

## Qué hacen nuestros cinco referentes

| Proyecto | Resultado de la inspección | Pista para la transferencia |
|---|---|---|
| [AfterScan](https://github.com/jareff-g/AfterScan/blob/master/AfterScan.py) | El programa revisado escribe imágenes procesadas. No encontré un exportador de tracking nativo para Fusion en su README y archivo principal inspeccionados. | Flujo de revisión útil; no aporta en lo revisado el puente que buscamos. |
| [PerfPan](https://github.com/arnean/PerfPan/blob/master/README.md) | Su registro puede reutilizarse como `hintfile`; el plugin AviSynth lee offsets por cuadro sin ejecutar de nuevo la búsqueda para los cuadros indicados. | Precedente muy cercano de datos separados del motor de seguimiento, aunque no de importación directa a Resolve. |
| [Stabilo](https://github.com/rfonod/stabilo/blob/5ea5aa9f20f2be3e242a0633c1c04bb502c0ca5d/README.md) | Expone la matriz actual→referencia mediante API, además de sus salidas de vídeo/trayectorias. No encontré en la documentación revisada un exportador Fusion. | La matriz es una salida reutilizable; hace falta adaptar su representación al host. |
| [vid.stab](https://github.com/georgmartius/vid.stab/blob/master/docs/trf-format.md) | Guarda `.trf` entre detección y aplicación. Importante: el formato moderno contiene mediciones locales; la transformación global se obtiene después, no es simplemente una lista de matrices finales. | Buen patrón de dos etapas, sin compatibilidad directa demostrada con Fusion. |
| [Super8FilmScanner](https://github.com/stuartpittaway/Super8FilmScanner/blob/main/Python/ImageRegistrationCropping.py) | El alineado revisado escribe PNG; el README propone usar Resolve para montar las imágenes. No encontré exportación de tracking en esos archivos. | No confundir importar imágenes con importar medidas sobre los originales. |

Las ausencias anteriores están acotadas a los archivos inspeccionados; no son una afirmación de inexistencia en todos los forks o versiones.

## Precedentes más directos

**Mocha Pro → Fusion.** Su guía documenta `Fusion Tracker Data (*.comp)`: exporta las cuatro esquinas de su superficie y crea un **Tracker de Fusion**, con operaciones de match move/corner positioning. Eso demuestra un intercambio de datos hacia nodos nativos; no demuestra inyección en el PlanarTracker de Blackmagic. [Guía oficial, Exporting Tracks to Blackmagic Fusion](https://borisfx.com/documentation/mocha/2026.5.0/#_exporting_tracks_to_blackmagic_fusion).

Su API identifica ese exportador como `fusion_tracker` y documenta opciones de inversión/estabilización. Esto orienta la investigación del formato sin exigir adoptar Mocha como dependencia de bisagra. [Guía Python oficial](https://borisfx.com/documentation/mocha/2026.5.0/python-guide/).

**Gyroflow → Resolve/OpenFX.** El programa guarda un proyecto de datos y su plugin lo aplica al material original dentro del editor. Es un precedente de arquitectura, no un formato al que podamos renombrar las matrices de bisagra: su modelo incluye movimiento giroscópico, lente y sincronización. [Repositorio oficial](https://github.com/gyroflow/gyroflow-plugins/blob/main/README.md), [documentación de Resolve](https://docs.gyroflow.xyz/app/video-editor-plugins/davinci-resolve-openfx). También se inspeccionó el [código del plugin OpenFX](https://github.com/gyroflow/gyroflow-plugins/blob/main/openfx/src/gyroflow.rs), que maneja tiempos de host y datos de proyecto; no se incorporó ese código.

**SynthEyes** documenta exportación a Fusion/Resolve en su flujo de tracking 3D. Refuerza la viabilidad del intercambio, pero es menos directo para nuestras correcciones rígidas 2D. [Nota oficial de exportaciones](https://borisfx.com/news/syntheyes-2024-5-work-faster-in-flame-and-more/).

## PlanarTracker y PlanarTransform: funciones distintas

El PlanarTracker estima movimiento y puede usarlo en Steady, Corner Pin o Stabilize. El PlanarTransform aplica el resultado ya calculado. Blackmagic documenta una curva Track con **matrices 4×4** y la creación del segundo nodo desde el primero. La guía de ejercicios permite retirar el tracker después. Esto respalda estudiar el nodo aplicador sin recrear todos los datos temporales del algoritmo de tracking. [Referencia de herramientas](https://documents.blackmagicdesign.com/UserManuals/Fusion9_Tool_Reference.pdf), [guía oficial de ejercicios, Match Moving with the Planar Transform](https://documents.blackmagicdesign.com/UserManuals/DaVinci-Resolve-17-Fusion-Visual-Effects.pdf).

Las referencias locales de esta instalación identifican `Dimension.PlanarTracker` y `Dimension.PlanarTransform`, y los controles `Track`, `CreatePlanarTransform`, `ReferenceTime`, `ScaleToSource` y `TransformClippingMode`. Están en `C:\ProgramData\Blackmagic Design\DaVinci Resolve\Support\Developer\Fusion\FusionToolReference.md`, secciones de esas herramientas. **La propia referencia local no documenta asignación directa del Track desde scripting.** Crear un nodo mediante AddTool no basta para demostrar que se puede cargar correctamente su dato matricial.

## Qué estructura de datos se encontró

Una composición pública con versión declarada Resolve Studio 21.1.1 muestra esta relación: `Dimension.PlanarTransform` tiene un input `Track` conectado a un `BezierSpline`. Sus claves contienen un valor tipado `Matrix`; aparecen `RefTime`, `RefSize`, `RefAspect` y `ToRef`, además de dimensiones y aspecto en la curva. También se observa un `Dimension.PlanarTracker` conectado a una curva del mismo tipo. [Artefacto primario publicado](https://pastecode.io/s/q02dywk0), [segunda composición](https://pastecode.io/s/5kk3f6ma).

Estos archivos son ejemplos anónimos de datos, no una API oficial ni una plantilla validada localmente. No se ejecutaron y no se copió su composición completa. El hallazgo es una pista concreta de serialización; no se presenta como un importador listo.

Estructura conceptual que investigar:

```text
PlanarTransform
    Track → curva con Matrix por fotograma
                matriz 4×4 + referencia + dimensiones/aspecto
    Input ← original de Resolve
```

No es una tecnología sin claves: sigue existiendo una curva matricial por cuadro. Una matriz 4×4 contiene más números que X/Y/giro. El posible beneficio es el tratamiento nativo del dato y sus controles, no una reducción garantizada de tamaño, memoria o tiempo de render.

## Cómo adaptar nuestras matrices sin recalcular tracking

bisagra ya conserva matrices 3×3 de original actual a referencia, en píxeles completos. Una transformación rígida cabe matemáticamente en una representación proyectiva y en una matriz homogénea 4×4. Eso hace viable estudiar la conversión, pero **no basta con rellenar una matriz de 16 números con los nueve existentes**.

Hay que verificar:

- Cambio de base entre píxeles y coordenadas del nodo, dirección de Y, centro de píxel y aspecto. Conceptualmente, una matriz cambia como `N_ref · M · inversa(N_src)`; los N concretos dependen de la convención nativa comprobada.
- Orden de almacenamiento y uso de vectores fila/columna en `ToRef`.
- Dirección: una corrección actual→referencia y un match move referencia→actual son inversos. El nombre del campo por sí solo no prueba cuál aplica el nodo a su imagen.
- Referencia temporal, tamaño y aspecto de la captura. Empezar una exportación en 0 no convierte 0 en la referencia física elegida por el usuario.
- Correspondencia después de cortar o desplazar un clip en Edit. Tiempo de timeline, tiempo de composición e índice de original deben mantenerse explícitos.
- Manejo de cuadros conservados sin corrección y exclusiones. No inventar matrices ni eliminar tiempo mediante un nodo que solo transforma imagen.

El modo Stabilize del tracker puede incluir suavizado: no debe añadirse al resultado de bisagra sin querer. Buscamos aplicar exactamente la corrección guardada, preservando el movimiento cinematográfico.

Para la ruta Tracker al estilo Mocha se pueden derivar trayectorias de puntos virtuales aplicando la matriz o su inversa a puntos de referencia. Serían puntos sintetizados a partir de la medida rígida, no detecciones nuevas. Tampoco esa ruta garantiza menor carga: cuatro esquinas suponen varias coordenadas animadas.

## Cómo avanzar sin repetir una importación masiva

1. Obtener, en un ejemplo separado, un PlanarTracker con unos pocos cuadros y el PlanarTransform que crea el propio Fusion. Guardar ambos con SaveSettings o copiar la estructura nativa, sin tocar la composición pesada. Este paso sería inspección del formato, no la prueba de rendimiento de la bobina.
2. Contrastar esos datos con casos conocidos de identidad, traslación horizontal/vertical y giro. Resolver orden, unidades, dirección y referencia con el render, no solo con lectura de parámetros.
3. Evaluar un `.setting`/`.comp` pequeño que use las matrices de bisagra y el mismo formato nativo. Solo después considerar una ruta de exportación en la app.
4. Comparar escalabilidad y edición antes de cargar 8.896 o 19.840 cuadros. PlanarTransform es el primer candidato nativo; Tracker es la alternativa con precedente explícito de exportador. Fuse/OpenFX quedan como alternativas si falta un contrato utilizable o el rendimiento nativo sigue siendo insuficiente.

**Estado documental inicial:** se identificaron precedentes, el tipo nativo y sus metadatos. Las pruebas posteriores se registran a continuación; la investigación documental por sí sola no demostraba conversión ni rendimiento.

## Actualización: prueba visual y exportación completa, 11 de noviembre

Se creó una prueba de 32 cuadros, 84–115, con referencia 100: Transform Control y PlanarTransform Direct/Inverse. El usuario informa que Control e Inverse estabilizan y Direct no. Esa observación favorece almacenar la inversa de la matriz normalizada original→referencia en Track. No equivale a una comparación de render píxel a píxel ni certifica giros: esta secuencia tiene Angle cero.

Se preparó `results/entrega_fusion_20261111/planar_completa_inverse`, exclusivamente con esa convención Inverse y el snapshot del trabajo completo: 19.840 cuadros, 95 originales sin corrección según la política autorizada. Contiene una curva matricial, un bootstrap con referencia 100 y 155 bloques externos de 128 claves. El Lua principal es pequeño y no incorpora las matrices como constantes de una única función. Cada bloque tiene checksum, checkpoint y lectura de matrices tras desbloquear la composición. No se retienen eventos de deshacer por bloque; se conserva el de creación sin limpiar el historial del usuario.

El intérprete instalado con Fusion compiló el importador y procesó matrices tipadas en un modelo de composición hasta 19.840/19.840, incluyendo pruebas de error/reanudación. Las matrices de los 32 cuadros coinciden exactamente con la variante Inverse observada por el usuario. Falta importar y reproducir la secuencia completa en Resolve, comparar bordes/filtrado y comprobar guardar/reabrir. Menos curvas no garantiza menor coste: cada clave matricial almacena más componentes. Instrucciones y límites en el `LEEME.md` de esa entrega; resultados en `verificacion_exportacion.json`.
