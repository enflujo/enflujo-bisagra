# Plan de mejora UX/UI de bisagra

Revisión: 16 de diciembre de 2026. Alcance: observación de la ventana de
Estabilización con un análisis completo y revisión del código de Fuente,
Estabilización, Revisión y Exportar video/datos. Implementado el 16 de diciembre
de 2026, con comprobación visual de Estabilización, Revisión y Exportar video
en 1024 × 768 y 1440 × 900, a escalas de Qt 100/150/200 %. Las pruebas de lectura
rápida con personas siguen siendo una validación de uso posterior.

## Resultado implementado

- Búsqueda que conserva reproducción/pausa en el visor y en Exportar video;
  arrastre con avance suspendido y reanudación cancelable con pausa explícita.
- Transporte con iconos SVG, nombres accesibles y superficie activa. Avanzar
  un fotograma sigue pausando para permitir inspección precisa.
- Un solo control temporal visible: mapa, cursor con cabeza y asas de tramo
  superiores. Flechas navegan; Alt y flechas ajustan inicio; Alt, Mayús y flechas
  ajustan fin. El clic elige tiempo, sin desplazarse al problema de una columna.
- Resueltos con una base tranquila, pendientes con marcas de mayor contraste,
  y exclusiones con trazo adicional. Detalle por fotograma siempre visible.
- Etapa seleccionada con marcador inferior, foco independiente y acciones
  principales adaptadas al estado. La finalización sustituye la barra al 100 %.
- Ayuda y ajustes técnicos plegables, panel lateral ocultable y cadencia
  personalizada visible al elegirla. Pausa/continuación del motor aparecen
  cuando corresponden; el transporte permanece separado.
- Decisión guardada y ajuste pendiente diferenciados en Revisión, mejor
  contraste de textos, acciones fijadas y contenido desplazable en ventanas
  pequeñas. Exportación también conserva sus acciones visibles.
- Estados de previsualización sin preparar, preparándose, vigente,
  desactualizada y fuera del tramo preparado.

Las capturas de comprobación y sus medidas quedan en
`results/revisiones_gui/`; las regresiones de interacción están en
`tests/test_reproduccion_ui.py` y las pruebas existentes de navegación,
revisión y exportación.

Validación completada: 285 pruebas aprobadas, sin errores, fallos ni omisiones,
con `.venv/Scripts/python.exe -B -m herramientas.probar`. Comprobación posterior
de las últimas interacciones de reproducción y exportación: 11 pruebas aprobadas.
Ruff y la comprobación de espacios del diff pasan. Las combinaciones revisadas
de texto activo y fondo superan una relación de contraste de 4,5:1.
El corredor de pruebas incorpora un reintento limitado del reemplazo del
informe ante bloqueos temporales de Windows; un bloqueo persistente sigue
siendo un error.

## Criterio de diseño

Al mirar la pantalla debe poder reconocerse dónde estoy, qué está ocurriendo,
qué requiere atención y qué puedo hacer, antes de leer instrucciones.

Aplicar las variables visuales de Bertin con una función consistente:

- Posición y proximidad para agrupar transporte, revisión y procesamiento.
- Valor luminoso y superficie para jerarquía y disponibilidad.
- Color para distinguir categorías; no usar una escala de colores como cantidad.
- Posición y longitud para tiempo y avance.
- Forma y textura como señales complementarias que también funcionen sin color.

La percepción selectiva de Bertin aporta el fundamento de esta propuesta;
los iconos por sí solos no garantizan que se reconozcan estados de un vistazo.
Referencias: [Axis Maps](https://www.axismaps.com/guide/visual-variables) y
[Universidad de Twente](https://ltb.itc.utwente.nl/509/concept/88863).

## Hallazgos y prioridades

| Prioridad | Hallazgo comprobado | Cambio propuesto |
| --- | --- | --- |
| P0 | `buscar_fotograma()` y `seleccionar_ordinal()` pausan al navegar; además, la selección cambia al visor de imágenes. | Conservar la intención de reproducción al buscar y mantener el medio adecuado. |
| P0 | `buscar_movimiento()` en Exportar video también detiene la reproducción. | Aplicar el mismo contrato de navegación en ambos reproductores. |
| P1 | El transporte muestra «Reproducir · pausado» / «Pausar · reproduciendo». El patrón se repite en Exportar video. | Botón de icono estable en tamaño, con tooltip y nombre accesible de la acción. |
| P1 | La ventana muestra un deslizador y un mapa de estados separados para el mismo tiempo. | Diseñar un único conjunto temporal con cursor compartido, mapa de calidad y límites de tramo claramente distintos. |
| P1 | Etapa seleccionada y acción principal comparten relleno violeta; foco y límites de tramo también usan violeta. | Diferenciar ubicación, acción, foco y selección mediante superficie, borde, posición y forma. |
| P1 | Con 4.469/4.469 procesados sigue destacando «Empezar estabilización», con progreso al 100 % y controles Pausar/Continuar deshabilitados. | Mostrar «Estabilización terminada» y destacar revisar pendientes o exportar según el resultado. |
| P1 | Hay siete categorías en la leyenda; aprobación y corrección manual comparten azul. | Vista general con grupos de atención y detalle por fotograma que distinga decisiones. |
| P1 | En Revisión, aprobar, guardar ajuste, conservar, excluir y quitar decisión son botones de aspecto equivalente; la decisión vigente se comunica mediante descripción. | Mostrar la decisión guardada por separado y jerarquizar la acción pertinente al cuadro. |
| P2 | La ayuda de arrastre del tramo es permanente; hay textos explicativos extensos en Revisión y exportación. | Ayuda contextual y detalles desplegables, conservando a la vista las consecuencias de las decisiones. |
| P2 | Verde y amarillo se usan como texto sobre fondos claros en el resumen/listado de Revisión. | Ajustar colores por superficie y comprobar contraste, selección y foco. |
| P2 | El panel muestra cadencia numérica y preset juntos; opciones técnicas y experimentales compiten con tareas frecuentes. | Aclarar preset/personalizado y agrupar ajustes técnicos en una sección secundaria. |

## 1. Contrato de reproducción y navegación

- Clic en un punto: si estaba reproduciendo, continúa desde el destino; si
  estaba pausado, muestra el destino y permanece pausado.
- Arrastre: recordar el estado al empezar, mostrar el destino mientras se
  arrastra y recuperar ese estado al soltar. Se admite detener temporalmente
  el avance para que no compita con el puntero.
- Flechas de anterior/siguiente: pausar y mostrar exactamente el cuadro elegido,
  porque son controles de inspección. Mantener esta distinción en sus tooltips.
- MP4 disponible: buscar sobre el reproductor sin cambiar innecesariamente al
  visor de imágenes. Sin MP4: conservar el estado del reloj de fotogramas.
- Respetar exclusiones y no reproducir una previsualización desactualizada tras
  cambiar decisiones o ajustes. Si hace falta regenerarla, indicar la causa
  y la acción disponible; evitar reproducir geometría anterior silenciosamente.
- Si el destino no está medido, indicarlo y definir explícitamente el siguiente
  destino reproducible. No mostrar la imagen anterior como si fuera el destino.
- Las respuestas asíncronas antiguas no deben mover el cursor ni reemplazar el
  cuadro más reciente. Una pausa explícita durante una búsqueda cancela la
  intención de continuar.

No basta con retirar las llamadas a pausar: también hay que conservar el visor,
la posición del MP4, los relojes y la coherencia con las lecturas pendientes.

## 2. Vocabulario visual de estados

| Estado | Señal propuesta |
| --- | --- |
| Disponible, sin seleccionar | Superficie neutra, texto legible y contorno discreto. |
| Etapa seleccionada | Fondo tenue, texto destacado y marcador persistente de posición. |
| Acción principal | Relleno de acento; una por región de tarea. |
| Deshabilitado | Menor contraste y sin respuesta de hover; motivo disponible también con teclado o junto al grupo cuando bloquee la tarea. |
| Foco de teclado | Contorno exterior inequívoco, independiente de selección y hover. |
| Hover | Cambio leve de superficie; no debe parecer selección persistente. |
| Presionado | Respuesta transitoria distinta del estado seleccionado. |
| Procesando | Progreso dentro de la región responsable y acción de pausa/cancelación pertinente. |
| Ajuste sin guardar | Marcador persistente próximo al ajuste y acción de guardar destacada. |
| Terminado | Confirmación compacta; el progreso deja de dominar la pantalla. |
| Aviso/error | Icono y texto breve con acción; color semántico consistente. |

Reproducción y procesamiento son estados independientes. El transporte usa
▶/Ⅱ; la barra del motor conserva palabras como «Pausar estabilización» cuando
haga falta evitar ambigüedad. «Limpiar estabilización» queda como acción
secundaria y separada de las acciones de avance.

## 3. Tiempo y calidad

- Un cursor de posición con cabeza visible; límites de tramo con asas de forma
  distinta y sombreado exterior. El color no será su única diferencia.
- Mantener la precisión temporal al hacer clic. Actualmente `objetivo()` puede
  elegir el cuadro de mayor prioridad representado en una columna: separar
  búsqueda temporal de navegación al problema, y mantener esta última explícita.
- En la vista general, hacer sobresalir pendientes y avisos sobre una base
  tranquila de cuadros resueltos. Añadir una marca redundante para exclusiones.
- La leyenda general debe explicar las categorías visibles. Mostrar aprobación,
  ajuste manual y conservación en el detalle y filtros sin perder información.
- Mantener a la vista posición, duración/tramo y un resumen de pendientes;
  trasladar instrucciones de arrastre a ayuda contextual.
- Evitar mensajes de estado dependientes solo del tooltip: la etiqueta de
  fotograma de Estabilización se crea oculta y contiene información útil.

## 4. Limpieza de textos y jerarquía

- Transporte: iconos vectoriales coherentes, área de clic suficiente y tooltip
  «Reproducir» / «Pausar». Eliminar los sufijos de estado duplicados.
- Mantener texto en acciones de dominio: «Revisar cuadro», «Conservar sin
  estabilizar» y «Excluir de vídeo» necesitan explicar su consecuencia.
- Retirar títulos repetidos donde la etapa seleccionada ya da el contexto.
- En Revisión, separar estado guardado, cambios pendientes y acciones. Mantener
  visible que excluir acorta el vídeo; llevar los detalles de interoperabilidad
  con Fusion/JSON/CSV a un apartado desplegable próximo a la decisión.
- En exportación, una acción principal para exportar y acciones secundarias
  para guardar ajustes, comprobar compatibilidad y pruebas de Fusion.
- Distinguir visualmente previsualización vigente, preparándose y desactualizada.
- Hacer el panel técnico plegable para recuperar espacio del visor; validar
  tamaños pequeños y escalado de Windows antes de fijar medidas.

## Orden de ejecución y aceptación

1. **Continuidad de reproducción.** Corregir ambos reproductores y comprobar
   clic/arrastre en reproducción y pausa, con MP4 y sin él, excluidos, destinos
   sin medir, lectura pendiente, extremos y pausa explícita durante la búsqueda.
2. **Controles y estados.** Aplicar el vocabulario visual al transporte,
   navegación y barra del motor; retirar textos redundantes. Verificar con
   teclado que foco, selección y disponibilidad se distinguen simultáneamente.
3. **Tiempo y jerarquía.** Unificar el conjunto temporal, reducir protagonismo
   de los cuadros aceptados y adaptar la barra a listo/en curso/pausado/terminado.
4. **Revisión y exportación.** Reducir ayuda permanente, destacar decisiones y
   cambios sin guardar, y homogeneizar previsualización y acciones principales.

Validación técnica: ejecutar `.venv/Scripts/python.exe -B -m herramientas.probar`
con pruebas de regresión de reproducción y navegación. Validación visual:
ventana amplia y pequeña, escalado 100/150/200 %, teclado, escala de grises y
contraste de textos/indicadores en todos sus estados.

Validación de lectura rápida: mostrar cada pantalla brevemente y comprobar si
se localizan etapa, tarea activa, pendientes y próxima acción sin recorrer los
textos. Ajustar el diseño según esos resultados; la mejora preatencional debe
comprobarse con uso, además de la revisión de código.
