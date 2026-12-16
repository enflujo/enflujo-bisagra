# Gu?a de uso de bisagra 0.1.0

Aplicación de escritorio de **EnFlujo** para estabilizar película digitalizada fotograma a fotograma mediante referencias físicas del soporte. Permite preparar referencias, seguir el análisis, revisar correcciones y exportar medidas o vídeo desde los originales.

La instalaci?n desde cero est? en [README.md](../README.md).

## Abrir

Para la versión portátil de Windows, extrae el ZIP completo y abre **bisagra.exe** con doble clic. No necesita Python instalado. Si trabajas desde fuentes en este espacio, **Abrir bisagra.vbs** utiliza el entorno local `.venv` preparado. La aplicación no necesita un navegador.

Para instalar el paquete con la interfaz de escritorio:

```powershell
python -m pip install ".[escritorio]"
bisagra-escritorio
```

También se puede ejecutar directamente:

```powershell
python -m bisagra_escritorio.aplicacion
python -m bisagra --ayuda
```

## Recorrido de la interfaz

En **Exportar datos**, el recorrido hacia la página Fusion de Resolve tiene tres pasos:

1. **Preparar el importador**: la aplicación busca la carpeta `Scripts/Comp`
   en las ubicaciones de Windows, macOS y Linux. Puedes elegir otra carpeta;
   la elección se recuerda. El estado indica si falta el importador, si está
   al día o si hay una versión diferente. **Actualizar importador** guarda
   una copia del archivo anterior antes de reemplazarlo. Una ruta sugerida
   no confirma que Resolve esté instalado ni que haya cargado el script.
2. **Exportar los datos**: el botón **Exportar datos para Fusion…** permanece
   visible arriba, incluso al desplazarte por la pantalla. Elige PlanarTransform
   (experimental) o Transform, decide qué hacer con los cuadros pendientes y
   pulsa ese botón para seleccionar dónde guardarlo.
   El paquete incluye una guía con el archivo de carga, los originales y el
   tramo exacto. Puedes abrir su carpeta o copiar la ruta del archivo de carga.
3. **Importar en Fusion**: abre la secuencia original en Resolve, entra en
   Fusion y ejecuta **Espacio de trabajo / Workspace → Scripts → bisagra
   Importar**. Elige `cargar_planar_completa.lua` o `cargar_transform.lua` del
   paquete y pulsa **Importar / reanudar**. Al indicar **COMPLETO**, conecta el
   nuevo nodo entre MediaIn y MediaOut y revisa la reproducción.

En esta pantalla se ocultan la línea de tiempo y los controles para empezar
la estabilización. Después de exportar, el archivo que debes elegir aparece
en un campo separado de los cuatro pasos de importación. Los requisitos de
la secuencia se consultan con **Ver requisitos de la secuencia**.

Conserva juntos todos los archivos del paquete. La importación requiere las
imágenes originales, su resolución y correspondencia de un original por
fotograma, sin cambios de velocidad ni desplazamiento del inicio. Los ajustes
de Exportar video no se trasladan a estos datos. El importador gráfico depende
de la disponibilidad de UIManager en la edición de Resolve. El puente actual
requiere MediaIn de Resolve; no admite Loader de Fusion Studio. JSON y CSV
siguen disponibles para otros programas, con los pasos de Fusion ocultos.

En **Fuente**, puedes dibujar referencias arrastrando sobre el fotograma desde
que se carga la imagen, sin ejecutar la detección automática y también si esta
no encuentra perforaciones. Los recuadros se validan al iniciar la estabilización;
si alguno falla, se conserva para poder ajustarlo. La detección automática incluye
umbrales altos para distinguir perforaciones sobre película clara, como en
capturas de 16 mm con perforaciones a ambos lados.

Los visores de Fuente, Estabilización y Revisión muestran el original en color
con la corrección geométrica correspondiente. La imagen monocroma y los filtros
que ayudan a OpenCV se mantienen separados de la vista. Los DNG requieren un
revelado de previsualización; las fuentes monocromas conservan su aspecto.
Los DNG Bayer con `h-flip` de captura (orientación EXIF 2) se reflejan una sola
vez en el análisis, el visor y la exportación, sin modificar los originales.
Las coordenadas se refieren a esa imagen orientada. Si ya había un análisis
de esos DNG hecho sin aplicar la orientación, vuelve a detectar las referencias
y crea otro análisis; sus matrices anteriores no se reutilizan.
Los vídeos comparativos antiguos en gris pueden prepararse de nuevo sin repetir
el análisis. La revisión de preparaciones útiles según la captura está en
[COMPARACION_REFERENTES.md](historial/COMPARACION_REFERENTES.md).

En **Fuente → Detectar dentro de los recuadros**, los recuadros dibujados
declaran las zonas de soporte físico donde buscar. Pueden contener una o varias
perforaciones, con margen, completas o cortadas por el sensor. Esta búsqueda
admite cualquier posición dentro de esas zonas y no usa las franjas habituales
del detector automático. Dibuja sobre el soporte, evitando la escena; un
rectángulo repetible de la imagen no demuestra que sea una perforación. Los
límites de un recuadro no se utilizan como bordes físicos. El recuadro selecciona
las perforaciones en el fotograma de referencia; la calibración conserva su
contexto y el seguimiento permite los mismos movimientos que el detector automático.
Si ya tienes referencias comprobadas y esta búsqueda obtiene menos, conserva
las anteriores y lo indica, siempre que no hayas cambiado sus recuadros, la
fuente, la preparación o el fotograma solicitado. Después de detectar,
revisa las referencias propuestas antes de estabilizar. Las zonas usadas se
recuerdan en el proyecto y en la calibración del análisis.

**Comparar referencias vecinas** es opcional. Evalúa
como máximo tres fotogramas con las mismas muestras locales de comprobación.
Si empatan, conserva el elegido; si una vecina ofrece mejor cobertura de
referencias en las muestras, muestra el índice efectivo en Fuente y guarda qué fotogramas se
compararon. No modifica los originales ni los análisis anteriores. Esta opción
no garantiza que todos los cuadros de una bobina tengan soporte observable.

En **Fuente → Preparar imagen para el motor…** puedes comparar el original con
la intensidad que recibirá el motor y ampliar las referencias. La herramienta
avanzada permite suavizado gaussiano y contraste local CLAHE, desactivados por
defecto, con vista previa inmediata. **Bordes · diagnóstico** muestra otra
representación para inspeccionar el contorno, sin sustituir la intensidad de
entrada. Elige otro fotograma en Fuente y vuelve a abrir la herramienta para
comprobar el ajuste con otras muestras de la captura.

**Aplicar a la próxima detección** guarda los ajustes en el proyecto e invalida
las referencias preparadas si cambian. Vuelve a detectar las referencias antes
de estabilizar: el mismo procesamiento se utiliza en las muestras de detección,
la calibración y todos los fotogramas. La calibración guarda sus parámetros;
los originales, el visor en color y los análisis existentes se conservan.

Para comparar el estimador nuevo con otras bobinas, abre una estabilización habitual
terminado o pausado y elige **Estabilización → Probar estabilización adaptable…**.
Selecciona un tramo o todo el intervalo medido y
pulsa **Generar comparación**. Admite referencias físicas completas o parciales,
con o sin overscan. Guarda otro proyecto, vistas y, por defecto, vídeo para
reproducción fluida. **Abrir resultado** carga esa copia. El análisis original y
las decisiones manuales se conservan.

Junto a `comparacion.bisagra`, `resumen_adaptable.json` cuenta los cuadros
ajustados y aquellos que conservan el resultado anterior; `mediciones_adaptables.json`
registra la evidencia. Para informar un problema, indica la carpeta del ensayo,
los índices y lo observado: giro residual, corrección falsa, desplazamiento o
reproducción. Es experimental: depende de evidencia física suficiente, sin
presuponer formato ni overscan. El alcance y la revisión de código de los
referentes se detallan en [COMPARACION_REFERENTES.md](historial/COMPARACION_REFERENTES.md).

La detección admite también perforaciones cortadas por dos bordes adyacentes
del sensor. Calibra la esquina física visible y exige contraste en ambos ejes,
persistencia entre umbrales y seguimiento repetible; excluye los límites fijos
del sensor. Una sola línea o un recorte de la zona de búsqueda no sustituyen
esa evidencia. Las dimensiones ocultas quedan declaradas como no observables.

En las nuevas calibraciones cortadas por dos bordes, la zona incluye el
contorno visible completo y conserva una esquina compacta para localizarlo.
El contorno se mide con máscaras que excluyen el interior uniforme y el sensor.
Solo afina la posición si concuerda con la esquina, tiene información en ambos
ejes y supera las comprobaciones de ida/vuelta y de varios anchos de máscara.
Si falla, conserva la medida compacta. Las calibraciones anteriores, completas
o cortadas por un solo borde mantienen su ruta. Reinicia la aplicación y vuelve
a detectar las referencias para generar las plantillas nuevas; los análisis
guardados se conservan.

La barra de etapas permanece visible en todas las vistas. El único menú es **Proyecto**: Nuevo, Abrir, Guardar, Guardar como, **Abrir reciente**, **Abrir análisis sin proyecto…** y **Almacenamiento y caché…**. Los diez proyectos abiertos o guardados más recientemente se recuerdan entre sesiones. Vaciar la lista no borra sus archivos.

- **Pausar y Continuar**, junto a la barra de progreso, guardan el avance y comprueban la fuente, la compatibilidad del motor y las medidas antes de continuar en la misma carpeta. Se recuperan los bloqueos de procesos que ya terminaron. Los fotogramas confirmados se conservan; si otro proceso sigue trabajando o un bloque está dañado, la continuación se detiene con una explicación.
- **Estabilización → Exportar video del tramo analizado…** prepara una copia de un tramo continuo medido y abre su exportación de video, aunque la secuencia esté incompleta. Si hay varios tramos, permite elegir uno.
- **Proyecto → Abrir análisis sin proyecto…** permite recuperar una carpeta de medidas antigua o cuyo proyecto se perdió. Para el uso habitual basta **Proyecto → Abrir**.

Las acciones que requieren medidas se habilitan cuando existe un análisis. La prueba adaptable permanece en Estabilización; la entrega habitual se prepara en Exportar video.

**Proyecto → Almacenamiento y caché…** muestra los análisis encontrados, su tamaño total, el espacio de caché y los proyectos conocidos que los enlazan. Los análisis se guardan para poder recuperarlos aunque no hayas guardado un archivo de proyecto; pueden acumularse. El panel revisa las carpetas de trabajo conocidas, el destino actual y los proyectos de las carpetas conocidas. **Revisar otra carpeta…** añade ubicaciones anteriores o personalizadas; un proyecto guardado fuera de las carpetas revisadas puede no aparecer como enlace.

Puedes seleccionar varias filas con Ctrl o Mayús, usar **Seleccionar todos** o **Quitar selección**. El panel muestra el tamaño total y la caché de la selección. **Limpiar caché de la selección** elimina vistas, copias de reproducción y partes temporales de video que se regeneran desde los originales y las medidas. Conserva medidas, revisiones y entregas. **Eliminar análisis seleccionados…** pide una única confirmación con la cantidad y el tamaño; los detalles enumeran las carpetas y los proyectos enlazados. Borra toda la carpeta de cada análisis confirmado, incluidas las exportaciones guardadas dentro. Los proyectos externos permanecen, pero pierden el enlace a esas medidas. El análisis abierto se omite de la eliminación. Si otro está en uso o no se puede procesar, la operación continúa con los demás y muestra cuáles fallaron. Las carpetas con enlaces o que se solapan con originales no se eliminan automáticamente.

1. **Fuente.** Elige la carpeta y carga la secuencia: el fotograma de referencia actual aparece automáticamente. Cambiar su número, mover el deslizador o elegir un archivo actualiza el visor. Detecta las referencias y comprueba los recuadros numerados. La tabla permite activar únicamente las referencias que pertenezcan al soporte físico. La rueda amplía y arrastrar desplaza la imagen; «Ajustar a la ventana» recupera el encuadre completo.
2. **Estabilización.** El visor muestra la referencia al entrar. Arrastra las barras de inicio y fin en la línea de tiempo para elegir el tramo; los extremos incluyen ambos fotogramas y el contador muestra cuántos se procesarán. Esta selección conserva las referencias preparadas y puede dejar la referencia fuera del tramo de salida. Configura el destino y las tareas simultáneas e inicia el análisis. Durante el proceso, el visor reutiliza las imágenes del motor con un máximo de dos actualizaciones por segundo. Seleccionar un cuadro detiene el seguimiento automático de la vista. La cadencia afecta la reproducción, no las medidas.
3. **Revisión.** Revisa los cuadros pendientes, valida una estimación o guarda un ajuste manual. Las decisiones se conservan separadas de las medidas originales.
4. **Exportar datos.** Exporta las medidas en JSON o CSV, o prepara una entrega para Fusion. Los cuadros sin una corrección válida requieren una política explícita.
5. **Exportar video.** Ajusta giro, reflejos, recorte, márgenes y cadencia en **Encuadre**. En **Archivos · formatos y calidad**, marca uno o varios formatos y pulsa **Exportar formatos seleccionados…**. Elige una carpeta: todos los archivos se generan desde los originales y las matrices, compartiendo la lectura y transformación de cada cuadro.

Puedes seleccionar **ProRes 4444**, **ProRes 422 HQ** y **H.264** en una sola operación. En H.264 elige CPU o NVIDIA NVENC y ajusta calidad y velocidad. Las opciones Alta, Equilibrada y Compacta proponen valores 18, 23 y 28; también puedes introducir un valor personalizado. CRF corresponde a CPU y CQ a NVIDIA: sus números no son equivalentes entre codificadores. Un valor menor suele conservar más detalle y generar archivos mayores. La velocidad de codificación cambia el tiempo dedicado a comprimir, sin cambiar la cadencia del video. NVENC requiere una GPU y un controlador compatibles; **Comprobar compatibilidad** prueba todos los formatos seleccionados.

**Exportar una muestra con los ajustes finales** permite elegir el índice inicial de salida, contado desde cero después de quitar los cuadros excluidos, y una duración máxima entre 0,1 y 30 segundos. El último cuadro puede completar la fracción de segundo hasta la siguiente frontera de fotograma. El plan muestra la cantidad y duración efectiva, limitada por el final de la secuencia. Las muestras usan los originales y la codificación elegida; la previsualización de trabajo sirve para revisar movimiento y encuadre.

**Guardar ajustes** conserva el encuadre, los formatos, la calidad y la muestra del proyecto actual. Esta ventana no incluye controles para gestionar configuraciones reutilizables.

El plan muestra nombres, dimensiones, cadencia, cuadros, duración, formato de píxel y calidad. Escribe solo el identificador en **Nombre base de los archivos**, por ejemplo `rollo07`. bisagra añade la fecha de exportación en la zona horaria local del computador, el códec/perfil, las dimensiones efectivas y una versión de al menos tres dígitos: `rollo07_20261210_prores422hq_4056x3040_v001.mov`. CPU y NVIDIA producen el códec `h264`; el motor concreto se registra en el JSON. Las muestras añaden `_muestra` al nombre base antes de la fecha.

Todos los formatos de un lote comparten fecha y versión. La numeración continúa entre sesiones, fechas y carpetas de destino mediante reservas persistentes en `exportaciones/` dentro del trabajo, contrastadas con las versiones encontradas en el destino. No se reciclan números de intentos fallidos o cancelados ni se rellenan huecos al borrar archivos. Al guardar el proyecto `.bisagra` se incorpora ese historial para trasladarlo con el análisis; guarda el proyecto después de exportar para actualizar su copia transportable.

Cada salida tiene un informe JSON y un archivo SHA-256. Todas se decodifican y verifican antes de publicar los nombres finales; si falla una salida o cancelas, se retiran los temporales del lote y se conserva la reserva de versión. Las entregas siguen siendo sin audio y no modifican las medidas del análisis.

Los botones superiores son la única navegación entre etapas y no llevan números. Fuente y Estabilización cambian juntos el visor y la columna de opciones, sin pestañas internas. La carga del fotograma de referencia conserva solo la última selección y no bloquea los controles.

Empezar estabilización y las acciones de pausa/continuación del motor están
junto al progreso. Al terminar, el resumen sustituye la barra al 100 % y se
destaca revisar pendientes o exportar. Limpiar estabilización queda separado
al extremo derecho: retira el análisis del proyecto y conserva las referencias
y los archivos anteriores. Los ajustes técnicos y experimentales son plegables.

El botón ▶/Ⅱ controla la reproducción del visor. Un clic o arrastre en el mapa
temporal conserva reproducción o pausa; durante el arrastre se suspende el
avance y se recupera al soltar. Pausar explícitamente cancela esa reanudación.
Anterior/Siguiente pausan para inspeccionar un cuadro. Las asas superiores
delimitan el tramo: con foco en la línea de tiempo, Alt y flechas cambian el
inicio; Alt, Mayús y flechas cambian el fin. Las flechas solas navegan.
La búsqueda durante reproducción omite excluidos y cuadros sin medir, eligiendo
el siguiente disponible o el último disponible si no hay uno posterior.

Exportar video conserva el mismo comportamiento al buscar. Fuera del tramo
preparado, una búsqueda en reproducción prepara una vista desde el nuevo
destino; si arrastras, espera hasta soltar. Los cambios de encuadre marcan la
previsualización como desactualizada. Reproducir prepara los ajustes actuales.
En ventanas pequeñas puedes desplazar el contenido sin perder las acciones de
validación o exportación. Las instrucciones y detalles de Fusion se despliegan
desde la ayuda de cada etapa.

La cadencia se configura en Estabilización; sus opciones indican los formatos habituales entre paréntesis. El formato permanece en Fuente. El análisis ya no genera un vídeo comparativo adicional: las imágenes por fotograma permiten seguirlo y revisarlo, y el vídeo de entrega se prepara en Exportar video.

Para ajustar una referencia, selecciona su fila, activa **Ajustar zona seleccionada** y dibuja una zona que contenga una perforación con margen. Si la captura no tiene overscan y la perforación queda cortada por un borde de la imagen, incluye sus dos esquinas visibles y extiende la zona hasta ese borde. La plantilla usa esas partes visibles para medir traslación, sin estimar el centro oculto ni usarla para calcular rotación. La aplicación recalibra esa región, exige reconocimiento en al menos el 75 % de las muestras y comprueba su acuerdo con las otras referencias. Si falla, conserva la propuesta anterior. El ajuste mantiene las casillas de selección existentes.

Al abrir un análisis guardado, Fuente muestra su calibración. Para cambiarla, carga la secuencia y detecta una nueva propuesta: los cambios no alteran las medidas del análisis existente.

Los seguimientos nuevos usan geometría física automática: además de localizar cada perforación, miden sus esquinas visibles de forma independiente. Tres o más observaciones de al menos dos perforaciones suficientemente separadas permiten ajustar traslación y giro, incluso con perforaciones recortadas. Si una región completa se reconoce pero sus esquinas por separado no, puede aportar una única observación; no se cuentan a la vez esa región y sus esquinas. El ajuste equilibra el peso de cada perforación, descarta esquinas dañadas cuando hay mayoría de evidencia y admite pequeñas diferencias locales dentro del error medido. El consenso de traslación comprueba el residuo de cada región respecto del ajuste. Con una sola referencia fiable se conserva la traslación.

Cuando una traslación explica las regiones dentro del error permitido, el giro requiere confirmación de las orientaciones medidas dentro de las perforaciones. Así, una variación de forma o posición entre huecos no se convierte automáticamente en un balanceo de toda la imagen. Si la traslación es insuficiente, un ajuste rígido puede resolver el cuadro cuando sus observaciones independientes sostienen una pose coherente.

Si un salto de arrastre saca la perforación de su zona inicial, el motor intenta recuperarla dentro de los límites de movimiento de la captura; las zonas de búsqueda explícitas del perfil siguen siendo límites. Cuando cambia la luminosidad alrededor del hueco, también puede refinar la posición mediante sus bordes. Estas alternativas mantienen las comprobaciones de pico único, contraste, error de ida y vuelta, escala y movimiento; la escena no interviene en la corrección. Las matrices de entrega se ajustan en los píxeles originales para conservar una transformación rígida aun cuando la previsualización tenga redondeos de tamaño.

Los análisis guardados conservan su modelo y sus medidas. Para usar el motor actualizado se necesita un seguimiento nuevo. En la línea de órdenes, el perfil permite `--modelo fisico-automatico`.

## Proyectos y compatibilidad

Los proyectos usan únicamente **`.bisagra`**, con la identidad `bisagra` en su contenido. Al guardar un proyecto con análisis, el archivo incorpora las medidas, el progreso, las revisiones, la calibración y los ajustes de exportación. Las fotos originales y las vistas de vídeo permanecen fuera. Los proyectos de los nombres anteriores no se abren ni se migran.

Para trasladarlo, guarda el proyecto después de estabilizar o pausar y copia el **`.bisagra` junto con las mismas fotos** al otro computador. Al abrirlo, si falta la carpeta original, bisagra pide localizar las fotos. También puedes usar **Proyecto → Reubicar originales…**. Comprueba nombres y contenido SHA-256, admite fechas distintas por la copia y conserva las matrices y decisiones sin recalcular. Si falta la carpeta del análisis, reconstruye una copia local desde el proyecto; las vistas se regeneran. Guarda después para recordar las rutas locales. La primera comprobación al guardar y la reubicación leen todos los originales y pueden tardar con secuencias grandes.

Los `.bisagra` guardados con versiones anteriores solo contienen un vínculo al análisis. Ábrelos y vuelve a guardarlos en el computador donde todavía estén disponibles el análisis y las fotos para incorporar la estabilización antes de trasladarlos. Un vínculo cuyo análisis ya se perdió no permite reconstruir las medidas.

Al guardar, el mensaje distingue un proyecto con estabilización incorporada de uno que todavía no tiene medidas. Si faltan bloques de medidas o archivos de calibración, el guardado falla y conserva el proyecto anterior. Si abres un proyecto antiguo cuyo análisis no está disponible, Guardar también protege el archivo original para no borrar el vínculo necesario para recuperarlo.

La reanudación comprueba la firma del motor actual de bisagra. No se traducen firmas de los nombres anteriores ni se mezclan sus estimaciones. Los identificadores de Python, Qt, FFmpeg y Fusion se conservan cuando pertenecen a esas herramientas externas.

## Diseño y desarrollo

La interfaz usa el logo y la tipografía de EnFlujo suministrados por la app Convertidor AV, con fondo claro, bordes rectos y acento violeta. Los recursos están incluidos en el paquete; no se descargan al abrir la aplicación.

Los módulos de la aplicación se encuentran en `bisagra/` y `bisagra_escritorio/`. Las etapas se reflejan en `fuente.py`, `estabilizacion.py`, `panel_exportar_datos.py` y `dialogo_exportar_video.py`, junto a sus clases y métodos de navegación. Los nombres nuevos del código propio y los textos de interfaz se escriben en español. Los identificadores de bibliotecas externas y las claves de formatos históricos se mantienen cuando son necesarios para su funcionamiento. Las nuevas entregas de datos se llaman `estabilizacion.json`, `estabilizacion.csv` o `*.estabilizacion.tsv` según la salida elegida.

Para ejecutar las pruebas:

```powershell
python -B -m herramientas.probar
```

La documentación de experimentos y resultados anteriores se conserva en [DOCUMENTACION_PROTOTIPO.md](historial/DOCUMENTACION_PROTOTIPO.md) y en los informes del repositorio. Describe el estado de cada ensayo en su fecha; no certifica toda una bobina ni la reproducción en tiempo real.

La interfaz web del prototipo se retiró; la aplicación vigente es la de escritorio. Las cachés, los paquetes de distribución generados y los metadatos de instalación no son fuentes del proyecto y pueden regenerarse. Los proyectos, resultados de análisis, pruebas e informes de investigación se conservan.
