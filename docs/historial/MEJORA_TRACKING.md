# Corrección del seguimiento cerca del límite de búsqueda

## Resultado

Se corrigió el seguimiento de perforaciones en los nuevos análisis de la app. La muestra EF_26_00030-EF_26_00031, cuadros 00000–00095 con referencia 00024, pasó de **42/96 aceptados y 54 para revisión a 93/96 aceptados y 3 para revisión**. Se conservaron todos los umbrales numéricos y la referencia física elegida. No se procesó la bobina completa.

Reabre bisagra y usa **Abrir prueba guardada…** con:

```
results/tracking_improvement/validated_96_20261110_111126
```

Contiene análisis, calibración y comparación original/estabilizado de 96 cuadros, comprobada con FFprobe y decodificación completa a **18 fps exactos**. Puedes usar **Siguiente problema** para revisar 00027, 00029 y 00031. Es una prueba de diagnóstico; no establece la cadencia definitiva de cualquier película.

Para nuevos trabajos, reinicia la aplicación, elige el fotograma limpio y vuelve a **Detectar referencias automáticamente**. Las propuestas nuevas activan la corrección. Los análisis y las calibraciones anteriores no se modifican automáticamente.

## Causa y cambio

La ROI de calibración se reutilizaba como recorte rígido de la imagen donde buscar la plantilla. Esto exigía que **toda la plantilla**, incluido su margen, cupiera dentro de la ROI. Una perforación completamente visible en el sensor podía quedar cortada por ese recorte artificial al desplazarse hacia el borde de la ROI.

En la muestra, la ROI comenzaba aproximadamente en Y=315, a resolución de análisis. Muchos cuadros tenían la perforación lo bastante arriba para que parte de la plantilla quedara fuera de esa ventana. Los 54 rechazos se dividían en 21 coincidencias contra el borde y 33 coincidencias débiles. La recuperación parcial encontraba frecuentemente dos esquinas inferiores, pero su diferencia superaba el consenso exigido. No se aumentó esa tolerancia.

La opción de ancla `search_halo: true` añade un margen de lectura de aproximadamente media plantilla alrededor de la ventana. Solo admite posiciones cuyo **centro físico permanezca en la ROI original**, tanto al buscar el pico como después del refinamiento ECC. El margen aporta píxeles de contexto, sin ampliar los centros físicos permitidos, ni rellenar píxeles fuera del sensor. Las esquinas parciales conservan el centro de la perforación completa para aplicar ese mismo límite.

Las propuestas automáticas nuevas usan esta opción. Su valor ausente/falso conserva el comportamiento anterior. Se mantiene correlación mínima, separación entre picos, refinamiento de ida y vuelta, límite de desplazamiento, consenso y restricciones de rotación. No se usan el movimiento de escena, interpolación temporal ni matrices anteriores para cubrir fallos.

La suciedad visible en la referencia se investigó por separado. Una máscara que excluía el interior mejoraba algunas puntuaciones, pero no recuperó cuadros adicionales; no se incorporó esa variante. La mejora procede del margen de búsqueda.

## Evidencia limitada y controles

| Muestra | Anterior | Corregido |
|---|---:|---:|
| A: 00000–00095, diagnóstico principal | 42/96 | 93/96 |
| A: 00096–00119, sin usar para elegir el cambio | 10/24 | 24/24 |
| A: 10000–10023 | 1/24 | 24/24 |
| A: 19816–19839 | 0/24 | 23/24 |
| B: 00000–00023, otra captura/calibración | 24/24 | 24/24 |

Los tres rechazos del diagnóstico muestran saltos grandes de transporte y perforaciones próximas a los extremos, con otra perforación visible o parcialmente visible. No se forzó una identidad de perforación ni una corrección. El último cuadro de la muestra final también permanece rechazado durante un cambio fuerte de apariencia. Estos casos requieren revisión; cambiar el encuadre o aceptar otro agujero por parecido podría ocultar un fallo real.

La posición del borde se comprobó además mediante perfiles medianos de intensidad y picos locales cerca del perímetro calibrado, distintos de la correlación de plantillas. En los 93 aceptados del diagnóstico, el residuo mediano fue **0,94 píxeles originales**, percentil 95 **1,90 px** y máximo **3,56 px**. En la misma cohorte de 42 antes aceptados, la mediana pasó de **3,61 a 1,07 px** y el percentil 95 de **5,79 a 1,94 px**. La plantilla completa evita depender solo de las esquinas inferiores.

Este control usa un entorno acotado por la posición prevista, no anotaciones independientes ni verdad subpíxel. La suciedad, los contornos dobles y el cambio de contraste limitan su interpretación. En la muestra final el percentil 95 es aproximadamente 4,39 px originales, mayor que en las otras muestras; no se certificó la estabilidad de toda la bobina. Se inspeccionaron hojas de contacto del perímetro alineado y de los rechazos, sin usar el movimiento cinematográfico como referencia.

La calibración histórica sin la opción reproduce las **96 decisiones y todas las matrices aceptadas exactamente**, conservando sus 42 aceptados. Hay **40 pruebas automatizadas**; las cuatro nuevas comprueban desplazamiento conocido junto al límite de ROI, ambas polaridades, rechazo de duplicados y cuadros planos, centros fuera de ROI, límite real del sensor y compatibilidad de calibraciones antiguas. La comprobación de interfaz y persistencia del proyecto se mantiene compatible con trabajos anteriores.

Durante la verificación apareció además una pequeña desviación de timestamps al concatenar bloques NVENC. Se corrigió indicando la duración de cada bloque a partir de su cantidad de cuadros y fps. Una prueba de tres bloques de 32 cuadros produce ahora 96 cuadros a 18/1 fps; antes FFprobe informaba una fracción ligeramente diferente. No se remuestreó el vídeo ni se repitió la lectura RAW para unir bloques.

## Archivos reproducibles

- `results/tracking_improvement/validation.json`: diagnóstico, comparación de matrices, medidas de borde y vídeo comprobado.
- `holdout_validation.json`: tramos separados de comprobación.
- `legacy_parity.json`: equivalencia de la calibración antigua sin activar el margen.
- `preview_timing_fix.json`: prueba de timestamps con/sin duración explícita.
- `failure_contact.jpg`, `remaining_contact.jpg`, `holdout_contact.jpg`, `alignment_detail.png`, `end_detail.png`: inspección visual.
- `ablation.json`: comparación exploratoria de ventana y máscara; la máscara se descartó. No representa el algoritmo final.
- `initial_edge_check_rejected.json`: se conserva el primer control de borde descartado porque confundía una línea de suciedad con el perímetro. El control actual selecciona picos locales próximos al borde calibrado y se contrastó visualmente.

`validar_margen_seguimiento.py` reproduce las muestras cortas y la comparación, usando caché de las imágenes de análisis para no releer DNG en cada hipótesis. Los originales se abren para lectura y las salidas quedan en el proyecto. Ninguna de esas pruebas ejecuta un análisis de bobina completa.
