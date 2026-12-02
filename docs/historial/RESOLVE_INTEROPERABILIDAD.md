# Transferir transformaciones a DaVinci Resolve: investigación y prueba limitada

## Estado

**Revisión de estrategia, 11 de noviembre:** la importación de 8.896 cuadros terminó, pero el usuario informa que Resolve queda prácticamente inutilizable para edición/reproducción. La importación correcta de parámetros **no valida rendimiento de producción**. Se detiene el desarrollo de las curvas densas como ruta principal mientras se compara el coste de fuente, transformación, evaluación de curvas y controles visuales. Véase [ESTRATEGIA_INTEGRACION_RESOLVE.md](ESTRATEGIA_INTEGRACION_RESOLVE.md). Las pruebas cortas y descripciones históricas de abajo no certifican ese caso largo.

**Actualización: análisis completo.** La app ya permite elegir un original limpio como referencia y analizar **Toda la secuencia**. El botón **Exportar análisis completo a Fusion…** genera animación nativa mediante XYPath y tres BezierSpline (X, Y y Angle), una clave por cuadro, usando `AddModifier` y `SetKeyFrames`. Evita expresiones anidadas que crecerían con la bobina. Se comprobó la importación de 48 matrices guardadas en un nodo desconectado en Resolve 21.2.0.6 y se verificaron sus parámetros por API; el nodo temporal se eliminó después. La prueba no valida el render final ni las rotaciones de otras películas. Uso y límites actuales en [INTERFAZ_NATIVA.md](INTERFAZ_NATIVA.md#llevar-todo-el-análisis-a-fusion). Los apartados siguientes conservan la investigación y prueba inicial de tres cuadros.

La exportación de vídeo funciona independientemente de Resolve. Un MOV estabilizado contiene píxeles ya transformados; no transfiere las matrices al proyecto ni conserva las posibilidades del revelado RAW. Puede usarse para continuar edición/color, con las limitaciones de profundidad y color descritas en [EXPORTACION_NATIVA.md](EXPORTACION_NATIVA.md).

Para transferir estimaciones, **Fusion Transform animado mediante scripting es una ruta candidata documentada**. Se construyó un generador de prueba de tres cuadros, accesible mediante **Guardar prueba Fusion · 3 cuadros…**. Produce Lua y JSON de auditoría. No es un formato de intercambio inventado: el Lua llama a la API de Fusion; el JSON es documentación propia, no un archivo que Resolve importe directamente.

La instalación local declara **Resolve 21.1.2.10** en los metadatos de `Resolve.exe`. La API se encontró en `C:\ProgramData\Blackmagic Design\DaVinci Resolve\Support\Developer\Scripting\`, README actualizado el 31 de agosto de 2026. Se consultaron `README.md`, `DaVinciResolveScript.pyi`, el módulo de conexión y el ejemplo de composiciones por clip. Describen consola interna, `Resolve.Fusion()`, composiciones y su importación. El 10 de noviembre no había un proceso Resolve activo; `scriptapp('Resolve')` devolvió `None`. **El script no se ejecutó ni se renderizó en Resolve. No se afirma compatibilidad comprobada.** No fue necesario preguntar por la versión para completar las salidas convencionales.

## Diagnóstico de la primera ejecución en Resolve

Después de la preparación inicial, el usuario ejecutó el Lua y conectó el Transform. Una inspección de solo lectura confirmó que sus expresiones devuelven los valores previstos en tiempos 0, 1 y 2. Sin embargo, `MediaIn1` estaba leyendo **EF_26_00030-EF_26_00031**, mientras que aquel script contiene matrices de **EF_26_00032**. Esa ejecución confirma la carga de las expresiones, pero no permite evaluar la estabilización de la película mostrada.

Se preparó `results/fusion_source_check/EF_26_00030_31_correct_source.lua` con las matrices aceptadas 00000–00002 de la secuencia que está abierta. El nuevo generador verifica carpeta de MediaIn, dimensiones, píxel cuadrado y desfase de entrada antes de crear el nodo. Requiere exactamente un MediaIn. El informe `diagnosis.json` registra el origen detectado y los valores del nodo anterior; no se modificó la composición del usuario.

Para continuar, ejecutar el nuevo Lua y **sustituir** el nodo anterior por el nuevo, sin encadenar ambos. Las correcciones de esta secuencia son aproximadamente (0,0), (−3,613,−11,720) y (−3,011,−14,358) píxeles, X derecha/Y abajo. Sigue pendiente medir el render con la fuente correcta y comprobar la rotación.

## Rutas evaluadas

| Ruta | Evaluación |
|---|---|
| Entregar ProRes/H.264 estabilizado | Implementada y verificada localmente; transforma los píxeles fuera de Resolve. No importa matrices. |
| Fusion Transform, con Center/Angle animados | API real documentada; prueba generada con expresiones por cuadro. Falta contraste del render real. |
| Fusion `.comp`/`.setting` y `ImportFusionComp` | La API local expone importación de composiciones; no se fabricó un esquema de serialización sin validar. El script evita depender de ese esquema. |
| `TimelineItem.SetProperty` en Edit | Las propiedades permiten ajustes del clip. No se encontró aquí un contrato suficiente para importar esta serie de matrices por cuadro. No se presenta como puente temporal validado. |
| Scripting externo | Requiere Resolve activo y configuración de acceso; el README contempla preferencias en Studio. No se cambió esa configuración. La prueba puede ejecutarse internamente y no depende de una conexión externa. |

## Conversión candidata y condiciones

Las estimaciones guardadas son matrices 3 × 3 origen→referencia, píxeles completos, X derecha/Y abajo. No contienen perspectiva ni escala. Para ancho W y alto H, se calcula el centro de píxeles `c=((W−1)/2,(H−1)/2)`, el desplazamiento `d=M(c)−c` y:

```
Pivot = (0.5, 0.5)
Center = (0.5 + d.x/W, 0.5 − d.y/H)
Angle = atan2(−M[1,0], M[0,0]) × 180/π
Size = 1
```

Esto interpreta Center en coordenadas normalizadas y convierte Y hacia arriba. Trasladar el centro transformado evita confundir una rotación alrededor del origen con otra alrededor del pivote central. La reconstrucción matemática del ajuste rígido pasa una prueba con rotación alrededor de un pivote descentrado y traslación; **esta equivalencia algebraica no verifica la semántica real del nodo de una versión concreta de Fusion**. Hay que medir también sus centros de píxel, signo de giro, ventana de datos y concatenación.

La composición debe trabajar a resolución completa, píxel cuadrado y sin escalado de entrada, recorte, bisagra adicional ni cambio de velocidad. DNG originales o un revelado de calidad deberán conservar la misma geometría, orientación y correspondencia temporal. No se asume que cualquier lector DNG produzca ese encuadre. Un revelado rotado o escalado exige una conversión de base adicional, todavía no implementada.

La prueba usa los **tres primeros cuadros del análisis**, y exige que sean consecutivos, de iguales dimensiones y aceptados. El JSON registra nombre, tamaño/fecha, ordinal original, matriz y tiempo Fusion 0, 1, 2. Un rechazo bloquea la prueba, nunca se omite ni se rellena. El FPS indicado debe coincidir en la composición y en el material. Si la secuencia empieza en otro nombre, cuadro 0 de Fusion corresponde al primer nombre del manifiesto, no al número escrito en ese nombre.

Para mantener pequeña la prueba, Center y Angle utilizan expresiones por cuadro entero; fuera de 0–2 mantienen los extremos. No es una solución para una bobina, un retime, motion blur o interpolación subfotograma. El script no incluye el giro/recorte de entrega de bisagra. Rechaza matrices con escala, reflexión, perspectiva o valores inválidos.

## Prueba preparada y validación pendiente

Se generaron `results/desktop_export_validation_20261110_094418/fusion_3frame_probe.lua` y su JSON con 00000–00002 de EF_26_00032. Esos ejemplos reales son traslaciones; la rotación solo tiene comprobación matemática sintética.

Para la comprobación dentro de Resolve:

1. Abre una composición desechable a 4056 × 3040, 18 fps y píxel cuadrado. Carga esos tres originales, o un revelado que conserve sus coordenadas, sin escalado ni retime. Haz corresponder sus cuadros con los tiempos 0, 1, 2.
2. En la consola Lua interna, ejecuta `dofile([[RUTA_ABSOLUTA_AL_SCRIPT.lua]])`. El script añade un nodo Transform experimental dentro de una operación Undo; no guarda el proyecto, importa medios ni conecta nodos automáticamente. Se inspeccionó el código generado, pero sus llamadas concretas siguen pendientes de ejecución en esta instalación.
3. Conecta manualmente entrada → Transform → salida. Comprueba puntos físicos conocidos en los tres cuadros contra la transformación numérica. Mide posición, signo Y y ausencia de desfase temporal; repite con una señal sintética de rotación y marcadores asimétricos en esquinas y centro.
4. Desactiva o elimina el nodo al terminar. Antes de extenderlo, verifica pivote, filtro, bordes y render de alta profundidad. No esperes igualdad de píxeles con Lanczos4: Fusion puede usar otro filtro o concatenar transformaciones.

Solo después de esas medidas se puede ampliar a animación de una secuencia completa y discutir un flujo de color/RAW real. No hace falta incorporar una exportación previa de Resolve a la GUI de bisagra.

Fuentes oficiales: [Fusion Scripting Guide](https://documents.blackmagicdesign.com/UserManuals/Fusion8_Scripting_Guide.pdf), especialmente `Composition.AddTool`, `Operator.SetInput` y `PlainInput.SetExpression`; [Fusion Tool Reference](https://documents.blackmagicdesign.com/UserManuals/Fusion9_Tool_Reference.pdf), Transform. Son referencias históricas oficiales; el contrato actual disponible localmente se consultó antes de proponer la prueba.
## Cadencia de Fusion y del timeline

Para exportaciones largas, usa la [carga por bloques y su registro de diagnóstico](IMPORTACION_FUSION_POR_BLOQUES.md). El nuevo Lua carga primero hasta 128 cuadros y devuelve un controlador (`bisagra = dofile(...)`); continúa con `bisagra:run()` hasta COMPLETE. Sustituye la carga monolítica anterior y no conecta un nodo incompleto.

`comp:GetPrefs("Comp.FrameFormat.Rate")` consulta la preferencia Frame Format de la composición de Fusion; no consulta los FPS del timeline de Resolve. Se observó un valor 24 con proyecto y timeline configurados a 18. La exportación completa ahora informa esa discrepancia sin bloquearla: sus claves usan directamente índices enteros de originales y no convierten segundos ni multiplican por un cociente de cadencias. No cambies un timeline a 24 ni reexportes a 24 solo para satisfacer esa preferencia.

Se mantienen las comprobaciones de fuente, dimensiones, longitud y offset. Esas comprobaciones no prueban por sí solas la ausencia de retiming: hay que conservar un original por cuadro de composición, sin cambios de velocidad ni interpolación temporal. La discrepancia de Frame Format por sí sola tampoco demuestra que haya retiming. Véase el apartado Frame Format del [manual oficial de Fusion](https://documents.blackmagicdesign.com/UserManuals/Fusion7_Manual.pdf).
