# Giro físico denso: ensayo aislado

Este paquete no se importa desde el motor habitual ni cambia sus valores predeterminados. El ensayo usa las observaciones congeladas de un análisis como posiciones iniciales, vuelve a medir los contornos en los originales y genera resultados separados.

## Modelo

- Se limita la medición a bandas próximas al perímetro de cada perforación. El interior del hueco y los bordes del sensor no sirven como referencias.
- El ajuste enmascarado estima giro y traslación conjuntamente. Cada perforación tiene su propia traslación para evitar que sus diferencias de posición se conviertan automáticamente en giro.
- Se exige contraste, información angular después de eliminar la traslación, correlación en ambos sentidos, cierre geométrico y acuerdo entre varios grosores de máscara.
- Entre capturas se comparan las dos posibles direcciones de transporte. Una identidad de perforación necesita evidencia persistente y separación respecto de la alternativa.
- El grafo angular combina observaciones absolutas débiles con incrementos medidos sobre la misma perforación. No penaliza los saltos respecto del ángulo anterior: penaliza la discrepancia respecto del incremento observado. Un salto real medido se conserva.
- Los componentes sin referencia angular quedan en el resultado anterior. No se les asigna cero por conveniencia.
- La traslación se reajusta con peso equilibrado por perforación. La entrega es rígida en las coordenadas originales, sin escala ni deformación.

La estabilidad entre máscaras es un diagnóstico empírico, no un intervalo estadístico calibrado. El tratamiento de identidad está limitado por ahora a tramos con dos perforaciones parciales; requiere validación con otras bobinas, orientaciones, daños y pasos de transporte.

## Reproducir el ensayo

Desde la raíz del espacio de trabajo:

```powershell
.venv/Scripts/python.exe -m experimentos.comparar_rotacion
.venv/Scripts/python.exe -m experimentos.evaluar_rotacion
.venv/Scripts/python.exe -m unittest test_rotacion_densa_experimental
```

La primera orden mide por defecto 470–490. Guarda máscaras evaluadas, calidad, errores de cierre, hipótesis de transporte, poses y una caché verificada de las imágenes reducidas. Las ejecuciones posteriores reutilizan esa medición solo si coinciden el código de extracción, los parámetros, la calibración y el inventario.

Para otro tramo:

```powershell
.venv/Scripts/python.exe -m experimentos.comparar_rotacion --inicio 230 --cantidad 26
.venv/Scripts/python.exe -m experimentos.evaluar_rotacion --inicio 230 --cantidad 26
```

`--generar` añade una entrega nativa y un proyecto experimental, con película comparativa de 18 fps y caché de todos sus cuadros. Si ese destino existe, se detiene sin sobrescribirlo. La firma del estimador experimental es distinta: el motor habitual puede abrir y exportar el análisis terminado, pero no reanudarlo mezclando estimadores.

## Comprobaciones

El corredor compara las huellas de las medidas, la calibración y el vídeo de referencia antes y después. Las matrices nuevas se comprueban también con el contrato rígido de Fusion.

La evaluación mide por separado pendientes del tramo recto de las paredes de las perforaciones. El seguimiento de rasgos de la escena es únicamente diagnóstico y puede incluir movimiento legítimo de la cámara original; nunca interviene en el estimador.

Las pruebas incluyen giros conocidos, ambas polaridades y orientaciones, traslación de la misma perforación entre extremos del encuadre, regiones no observables, identidad ambigua, variaciones de punzonado, saltos reales y conservación del mapa de centros de píxel.

Los resultados de 470–490 se encuentran en `results/estudio_rotacion_sin_overscan/tramo_470_490/`. El proyecto independiente es `proyectos/castle_rotacion_experimental_470_490.bisagra`. No se ha promovido el ensayo al modelo predeterminado.
