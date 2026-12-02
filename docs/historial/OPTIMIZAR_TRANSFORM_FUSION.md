# Primera optimización de la ruta Transform existente

11 de noviembre de 2026. Se mantiene Transform + XYPath; no se cambia a PlanarTransform ni a un plugin.

## Qué se puede quitar sin cambiar la estabilización

La exportación de diagnóstico tiene 8.896 cuadros. Sus 8.896 valores de Angle son cero. Esa curva es redundante y puede sustituirse por un valor fijo. Las dos curvas de posición conservan exactamente sus valores: pasan de 26.688 a **17.792 claves animadas activas**. Esto reduce un tercio de las claves activas; no demuestra una mejora de un tercio de velocidad o RAM.

La exportación nueva de la app ya omite una curva de giro cuando todos sus valores son exactamente iguales. Si el giro cambia, la conserva completa. No usa tolerancias para suprimir movimientos pequeños. También desactiva Motion Blur en el nodo nuevo. Las matrices y los rechazos de tracking no cambian.

## Prueba en el nodo que ya está importado

No vuelvas a importar la bobina para esta primera prueba. En la misma composición, ejecuta:

```lua
dofile([[<CARPETA_DEL_PROYECTO>\results\fusion_import_diagnostics\optimizar_transform_actual.lua]])
```

El script identifica el nodo por el ID exacto de esa exportación y exige que la importación esté completa. Lee una sola vez la curva de Angle para confirmar que sus claves son realmente constantes. Si encuentra rotación variable, expresiones, claves adicionales o varios nodos con el mismo ID, se detiene. No elige el nodo seleccionado arbitrariamente.

Desconecta la curva constante, fija Angle y desactiva MotionBlur. Evalúa la constante fuera del bloqueo de edición. Si la comprobación falla, reconecta la curva original. Un modificador que siga compartido con otro input no se elimina. No modifica X/Y, el filtro de imagen, conexiones de imagen, resolución ni originales. No limpia el historial de deshacer y agrupa su cambio para Undo.

El registro es `optimizar_transform_actual.lua.log`, junto al script. Debe terminar con COMPLETE. Esa confirmación verifica la operación sobre el nodo, **no certifica fluidez de reproducción**.

Después, cierra los paneles Spline/Keyframes y desactiva Show Controls del visor para comparar la interfaz sin pedir que dibuje todos los controles de animación. El script deselecciona el nodo al finalizar. Comprueba por separado si mejora la respuesta en pausa y la reproducción en Edit. Si la sesión arrastra mucho historial de importación, guardar y reabrir una copia del proyecto puede servir como comparación adicional; el script no fuerza ese paso ni elimina el historial.

## Interpolación temporal frente a remuestreo de imagen

No se puede eliminar toda la animación: X/Y son precisamente la corrección distinta de cada cuadro. Las curvas existentes ya son lineales, con una clave en cada cuadro entero. Suprimir la interpolación entre claves no reduce su cantidad ni elimina el coste de transformar los DNG. El [manual oficial de Fusion](https://documents.blackmagicdesign.com/UserManuals/Fusion7_Manual.pdf) describe las modalidades escalonadas Step In/Step Out para cambios sin interpolación. Pueden estudiarse como definición de comportamiento subcuadro, sin prometer que resuelvan el rendimiento.

En esta primera optimización se mantiene la interpolación lineal para cambiar una sola causa de carga de datos y conservar el comportamiento temporal de X/Y. Con MotionBlur=0 y evaluación en cuadros enteros no se generan muestras temporales de desenfoque a partir del movimiento del nodo. Esto no garantiza que una cadena con retiming o interpolación temporal en otros nodos nunca solicite subcuadros; esa condición sigue fuera del contrato de la importación.

El filtro de remuestreo de **imagen** es otra cosa: permite desplazar fracciones de píxel con calidad. No se cambia a vecino más próximo, porque eso sí puede alterar la estabilización visible y la calidad.

## Comprobación y siguiente decisión

Las pruebas ejecutan el Lua con un modelo del host y verifican la curva constante, la conservación de una curva variable, las curvas compartidas y la restauración ante un fallo de comprobación. También se verifica que las exportaciones nuevas mantengan las curvas variables. No son mediciones del motor nativo de Resolve.

Esta prueba debe responder primero si la ruta actual vuelve a ser usable. Si no hay una mejora suficiente, no seguiremos acumulando microcambios ni descartando correcciones: se pasa a inspeccionar y probar el formato nativo PlanarTransform descrito en [INVESTIGACION_TRACKING_NATIVO_FUSION.md](INVESTIGACION_TRACKING_NATIVO_FUSION.md), con pocos cuadros antes de otra importación masiva.
