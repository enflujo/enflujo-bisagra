# Importación de curvas a Fusion: carga acotada y diagnóstico

Si ya terminaste de importar y el problema es la lentitud de edición/reproducción, **no vuelvas a cargar la bobina para la primera optimización**. Usa [la optimización del Transform existente](OPTIMIZAR_TRANSFORM_FUSION.md). Las exportaciones nuevas omiten la curva Angle cuando es exactamente constante; mantienen X/Y y las rotaciones variables.

Actualización del 11 de noviembre de 2026, después de que Resolve dejara de responder durante la importación.

## Qué se sabe y qué no

El Lua del Escritorio contiene 8.896 cuadros y 26.688 claves: X, Y y giro por cuadro. La versión anterior cargaba las tres curvas enteras con `SetKeyFrames`, pedía después `GetKeyFrames` de cada una solo para contar sus entradas y cambiaba `CurrentTime` dentro del bloqueo de la composición. No registraba la etapa en curso. Estas operaciones se retiraron o acotaron, pero **no se ha localizado todavía qué llamada concreta bloqueó la implementación nativa de Resolve**.

Las conexiones de lectura por la API externa no respondieron dentro del límite de prueba. Eso no demuestra por sí solo si el motivo es el bloqueo de Resolve o la disponibilidad/configuración de scripting externo. Solo se detuvieron los procesos auxiliares de esas pruebas; no se cerró Resolve ni se modificó su proyecto.

La primera prueba nativa suministrada por el usuario completó los lotes 0–383. Se detuvo controladamente al evaluar Y en 384, después de cargar X e Y del lote 384–511. La comprobación anterior evaluaba `GetInput` dentro del bloqueo de edición y no registraba el valor recibido; con esa evidencia no se distingue un valor almacenado incorrecto de una evaluación incoherente durante la edición. La actualización evalúa después de liberar el bloqueo, comprueba además el primer cuadro y el último del lote anterior, y escribe valor esperado, recibido, tipo y diferencia. No se relajó la tolerancia ni se acepta una discrepancia. El checkpoint se confirma únicamente después de todas las comprobaciones.

El mismo Lua de diagnóstico fue actualizado conservando su identificador y sus claves. Hay que volver a ejecutar `bisagra = dofile(...)` para cargar el código nuevo; un `bisagra:run()` sobre el controlador antiguo conserva el comportamiento anterior. Puede reutilizar el nodo existente y reintentar desde 384. Si la comprobación inicial falla devuelve el controlador con `lastError`, deja el nodo parcial desactivado e informa **IMPORT STOPPED, NOT COMPLETE**. `bisagra:inspect(384)` permite registrar las lecturas sin añadir claves. Esto no marca el cuadro como válido ni avanza la importación.

El [manual oficial de scripting](https://documents.blackmagicdesign.com/UserManuals/Fusion8_Scripting_Guide.pdf) documenta bloqueo de composición, curvas y carga de claves. La nueva estrategia usa esas APIs en lotes; su rendimiento y comportamiento concreto dentro de esta versión instalada de Resolve siguen pendientes de comprobar.

## Cómo cargar la copia de diagnóstico

Cuando Resolve vuelva a responder, guarda tu proyecto. Abre la composición correspondiente a la secuencia sin cambios de velocidad. En consola **Lua**, ejecuta:

```lua
bisagra = dofile([[<CARPETA_DEL_PROYECTO>\results\fusion_import_diagnostics\bisagra_mismas_matrices_por_bloques.lua]])
```

Esto solicita **solo el primer lote, hasta 128 cuadros**, en un Transform nuevo, desconectado y desactivado mediante bypass. No conecta ni reemplaza nodos existentes y no mueve el cabezal. En la consola deben aparecer las operaciones y el contador `128/8896`.

Si ese lote termina, continúa con:

```lua
bisagra:run()
```

Cada llamada solicita como máximo ocho lotes y devuelve el control al terminar un lote cuando alcanza un presupuesto orientativo de cinco segundos. **Ese presupuesto no puede interrumpir una llamada nativa de Fusion que no responde**: no es un timeout garantizado. Repite `bisagra:run()` hasta que indique `8896/8896 COMPLETE`. También puedes usar `bisagra:step()` para un único lote o `bisagra:status()` para ver el contador.

Solo al completarse se habilita el Transform. Conecta ese nodo en lugar del antiguo nodo de prueba/importación. El nodo parcial no debe usarse para evaluar estabilización.

Si cierras y vuelves a ejecutar el Lua en la misma composición, busca el nodo marcado con el identificador exacto de esa exportación y continúa desde su último lote confirmado. Si hay dos nodos con el mismo identificador se detiene para evitar elegir uno arbitrariamente. Un error a mitad de lote conserva el contador anterior y la repetición sobrescribe los mismos índices de ese lote, sin borrar los anteriores.

## Si vuelve a bloquearse

No repitas la carga en la misma sesión bloqueada. El archivo de texto junto al Lua:

```
bisagra_mismas_matrices_por_bloques.lua.import.log
```

registra la última operación antes de cada llamada: creación del Transform, creación de modificadores, carga X/Y/Angle, lectura de extremos y liberación de composición. Esto permitirá distinguir en qué llamada se queda. No se vuelve a leer una curva completa ni se intentan renders durante la carga.

La copia de diagnóstico conserva **exactamente las tablas de claves del Lua original del Escritorio**, incluidos sus 46 cuadros explícitamente sin corregir. Las decisiones posteriores de revisión no se mezclaron en esa copia. Para exportarlas, usa la exportación nueva de bisagra, que ya genera el importador por bloques.

## Comprobación realizada

Pasaron **53 pruebas automatizadas**. Se ejecutó Lua con el intérprete instalado de Blackmagic sobre un modelo de la API: límites de lote, fallo inyectado en Y después de cargar X, liberación de bloqueo/undo, continuación sin duplicar nodos, reintento sin perder claves y correspondencia exacta de índices/valores. También se ejecutó el modelo con las 26.688 claves reales y se compararon textualmente las tablas con el Lua original. **Esto no sustituye una prueba del motor de curvas dentro de Resolve** y no se usa como benchmark de su velocidad.

Evidencia: `results/fusion_import_diagnostics/bounded_import_report.json`. `full_mock_import_trace.log` procede del modelo de prueba; no es un registro de una importación real a Resolve.
