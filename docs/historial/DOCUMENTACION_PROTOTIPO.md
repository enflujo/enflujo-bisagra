# Estabilización experimental de capturas Gugusse

**Preparación para publicación (0.3.1.dev1):** proyectos `.bisagra`, revisión y encuadre integrados, caché de vistas, controles interactivos, pausa por cuadro confirmado y exportación de tracking visible con importador gráfico para Fusion. [Cambios, mediciones y condiciones pendientes](PREPARACION_PUBLICACION.md). Es un candidato local de desarrollo; falta certificar lecturas RAW sostenidas, importación gráfica nativa y correspondencia temporal con retimes.

**Interfaz nativa:** abrir `Abrir bisagra.vbs` con doble clic. Selecciona originales, pulsa **Detectar referencias automáticamente**, revisa las propuestas y pulsa **Empezar tracking**. Guarda un proyecto para retomar. El vídeo comparativo es adicional y opcional. Ya no requiere servidor web. Instrucciones históricas y mediciones en [INTERFAZ_NATIVA.md](INTERFAZ_NATIVA.md).

**Entrega de vídeo:** la interfaz nativa ya incluye rotación, recorte y exportación ProRes 4444, ProRes 422 HQ y H.264 reutilizando análisis terminados. Consulta [EXPORTACION_NATIVA.md](EXPORTACION_NATIVA.md) para uso, comprobaciones y límites de copia matriz, y [RESOLVE_INTEROPERABILIDAD.md](RESOLVE_INTEROPERABILIDAD.md) para la prueba Fusion experimental. Los scripts históricos descritos debajo se conservan como antecedentes.

**Trabajos largos y revisión:** pausa/continuación, mapa temporal, entrega de avances y aprobación/corrección/conservación/exclusión por cuadro. El vídeo comparativo es opcional y sus fallos no invalidan el tracking. [Recuperación del trabajo y guía de revisión](REVISION_PAUSA_Y_RECUPERACION.md); [comparación de referentes](COMPARACION_REFERENTES.md).

El desarrollo general continúa en **[bisagra 0.3](BISAGRA.md)**, con el paquete `bisagra/`, comandos reutilizables, referencias físicas adicionales, recuperación de perforaciones parciales, segmentación, perfiles, reanudación y revisión manual. Los scripts descritos debajo conservan la primera ronda de investigación y comparación.

Prototipo local de registro por traslación para las dos digitalizaciones Super 8. Lee DNG directamente y conserva los originales. No es todavía un sistema general de estabilización ni demuestra superioridad sobre DaVinci Resolve.

Consultar [el informe inicial](INFORME_INICIAL.md) y los resultados en `results/`.

La comparación posterior con la exportación ProRes está en [Comparación de rotación con Resolve](COMPARACION_RESOLVE.md). Incluye cinco tramos sincronizados, vídeos de tres columnas y métricas de oscilación angular.

## Tracking mientras se escanea

En **Revisión**, el selector de lista separa **Sin corrección fiable**, **Avisos con corrección disponible** y **Todos los pendientes y revisados**. El acceso general prioriza los cuadros sin corrección. «Siguiente pendiente» y el avance tras guardar respetan el filtro elegido. Los avisos indican una corrección aceptada que merece inspección; no exigen aprobación manual para exportar. Las decisiones ya guardadas se conservan.

Puedes iniciar el tracking mientras siguen llegando imágenes a la carpeta fuente. Cada análisis guarda una lista fija de los originales presentes al detectar referencias y conserva sus índices al pausar, continuar o exportar. Las imágenes añadidas después quedan para otro análisis; no se incorporan automáticamente al trabajo en curso. «Toda la secuencia» se refiere a esa lista fija.

Los originales de la lista deben estar terminados y no cambiar de tamaño o fecha. Si el último fotograma todavía se estaba escribiendo, vuelve a cargar la secuencia y detectar las referencias cuando termine ese archivo. Los trabajos antiguos sin lista guardada conservan su comprobación estricta del inventario completo.

## Reproducir en Windows

Se ejecutó con Python 3.14.8 en `.venv`. El Python global 3.15.2 no podía cargar las extensiones NumPy instaladas para 3.14; no se modificó esa instalación.

Desde la raíz `digitalizadora`, usando el entorno ya preparado:

```powershell
.\estabilizacion\.venv\Scripts\python.exe .\estabilizacion\inspeccionar_capturas.py
.\estabilizacion\.venv\Scripts\python.exe .\estabilizacion\experimento.py
.\estabilizacion\.venv\Scripts\python.exe .\estabilizacion\diagnosticos.py
.\estabilizacion\.venv\Scripts\python.exe -m unittest discover -s estabilizacion -p 'test_*.py' -v
```

Para instalar en un entorno nuevo, usar Python 3.14 y `pip install -r requirements-lock.txt` dentro de ese entorno. El archivo fija las versiones realmente utilizadas. Los directorios de entrada están en `inspeccionar_capturas.py`; los perfiles de captura, en `profiles.json`.

`experimento.py --resume` reutiliza ventanas existentes. Usarlo solamente sin cambios de código, perfil o fuentes; para nuevos parámetros ejecutar sin `--resume` o usar un proyecto de resultados nuevo. Los resultados de experimentos pueden sobrescribirse; los DNG de origen nunca son salidas.

## Componentes

| Archivo | Función |
|---|---|
| `inspeccionar_capturas.py` | Inventario de nombres y tamaños; metadatos de 24 muestras por secuencia; hojas de contacto; lectura CFA |
| `registro.py` | Contornos, ECC local, correlación de fase y aceptación conservadora; sin escritura de imágenes |
| `experimento.py` | Selección de ventanas y comparación reproducible de cuatro variantes |
| `diagnosticos.py` | Comparaciones visuales, superposiciones, diferencias, métricas sobre cohorte física y verificación SHA-256 |
| `generar_fotograma.py` | Aplicación independiente de una matriz a un DNG revelado a RGB16 |
| `test_registro.py` | Movimiento conocido, escena independiente, rechazos y coordenadas |

Cada `window_XXXXX` contiene `transforms.json`, `metrics.json`, cinco vídeos de diagnóstico, `comparison.mp4`, `trajectories.png` y diagnósticos de fotogramas. Donde hay detecciones aceptadas también se genera `overlay_difference.png`.

Las matrices son **origen → referencia**, en píxeles completos del sensor, X hacia la derecha e Y hacia abajo. Una matriz `null` significa **revisión necesaria**. Los vídeos muestran esos fotogramas sin corregir. `comparison.mp4` los identifica explícitamente. No hay interpolación temporal de estimaciones rechazadas.

## Renderizado de prueba explícito

Después de ejecutar los diagnósticos:

```powershell
.\estabilizacion\.venv\Scripts\python.exe .\estabilizacion\generar_fotograma.py `
  --source 'E:\__digitalizadora__\EF_26_00030-EF_26_00031\00000.dng' `
  --transforms 'estabilizacion\results\EF_26_00030-EF_26_00031\window_00000\transforms.json' `
  --output 'estabilizacion\results\render_check\otra_prueba_linear_srgb16.png'
```

Este adaptador exige un destino PNG explícito dentro del proyecto y no sobrescribe un archivo existente. Verifica secuencia, tamaño y fecha de la fuente contra el manifiesto. La imagen es RGB16, primarias sRGB y gamma lineal, sin perfil de color incrustado; el archivo JSON adjunto documenta el revelado. **Es una prueba técnica, no el formato máster acordado para Resolve ni un RAW estabilizado.** El demosaico precede a una sola transformación geométrica Lanczos4. Los bordes descubiertos son negros; no se recorta.

El revelado a RGB puede limitar valores o gamut respecto del RAW. Conservar 16 bits de salida no equivale a conservar todas las posibilidades de revelado del DNG. El máster y la gestión de color deberán definirse con el flujo real de Resolve.

## Límites del prototipo

- Solo traslación, un perfil de captura Super 8 y DNG Bayer comprobados en estas muestras.
- ECC y contorno observan la misma perforación; su acuerdo no es evidencia independiente.
- La variante híbrida valida referencias físicas y registra desacuerdo con el contenido; no fusiona todavía bordes de película ni movimiento cinematográfico.
- Los perfiles de otros formatos están desactivados hasta disponer de geometría, calibración y muestras verificadas.
- Los tramos cortos tienen referencias independientes; sus matrices no deben concatenarse para renderizar una bobina completa.
- No se implementaron corrección manual, detección completa de cortes/empalmes, rotación, escala, perspectiva ni deformación.

No se incorporó código de los repositorios investigados al prototipo. Las dependencias conservan sus propias licencias. Antes de distribuir binarios hay que revisar también las licencias de las bibliotecas incluidas, especialmente LibRaw.
