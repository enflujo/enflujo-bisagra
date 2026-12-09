"""Cierre reproducible de implementación y evaluación de preparación física."""

import json
from pathlib import Path

from bisagra.entrada_salida import guardar_json_atomico, huella_archivo, huella_datos
from bisagra_escritorio.estabilizacion import firma_estimacion

from .evaluar_preparacion_referencias import BASE, RAIZ, SALIDA


def main():
    comparacion = json.loads((SALIDA / "comparacion.json").read_text(encoding="utf-8"))
    corpus = json.loads((BASE / "corpus.json").read_text(encoding="utf-8"))
    copia = dict(corpus)
    firma = copia.pop("corpus_digest")
    assert huella_datos(copia) == firma
    config = json.loads((SALIDA / "zonas_fisicas.json").read_text(encoding="utf-8"))
    copia = dict(config)
    firma = copia.pop("configuration_digest")
    assert huella_datos(copia) == firma
    pruebas = json.loads((RAIZ / "results/publicacion/pruebas.json").read_text(encoding="utf-8"))
    assert pruebas["correctas"] and pruebas["ejecutadas"] >= 206 and not pruebas["omitidas"]
    control = json.loads((SALIDA / "control/resumen.json").read_text(encoding="utf-8"))
    asistida = json.loads((SALIDA / "asistida/resumen.json").read_text(encoding="utf-8"))
    entorno = json.loads((SALIDA / "control/entorno.json").read_text(encoding="utf-8"))
    assert firma_estimacion() == entorno["engine_signature"]
    assert comparacion["summary"]["control_matches_statuses"]
    for modo, datos in (("control", control), ("asistida", asistida)):
        assert datos["accepted"] + datos["review"] + datos["unmeasured"] == 864
        for identificador in ("C026", "C039", "C085"):
            assert not (SALIDA / modo / identificador).exists()
    for c in asistida["captures"]:
        if c["state"] != "measured":
            continue
        p = SALIDA / "asistida" / c["id"]
        cal = json.loads((p / "calibration/calibration.json").read_text(encoding="utf-8"))
        seleccion = json.loads((p / "preparacion.json").read_text(encoding="utf-8"))
        assert cal["profile"]["preparacion_referencias"] == seleccion
        assert seleccion["selected_index"] == c["reference_selected"]
        assert seleccion["requested_index"] == c["reference_requested"]
        assert len(seleccion["trials"]) <= 3
        esperado = next(x for x in corpus["captures"] if x["id"] == c["id"])
        fuente = next(f for f in esperado["frames"] if f["ordinal"] == c["reference_selected"])
        assert Path(cal["reference_file"]).name == fuente["source"]["name"]
        filas = [
            f
            for ruta in p.glob("ventana_*.json")
            for f in json.loads(ruta.read_text(encoding="utf-8"))
        ]
        assert len(filas) == 96 and len({f["ordinal"] for f in filas}) == 96
    archivos = [
        RAIZ / p
        for p in (
            "bisagra_escritorio/motor.py",
            "bisagra_escritorio/aplicacion.py",
            "bisagra_escritorio/estabilizacion.py",
            "tests/test_preparacion_referencias.py",
        )
    ]
    estado = {
        "phase": "preparacion_referencias_implemented_and_validated",
        "implementation_cycles": 1,
        "corpus_digest": corpus["corpus_digest"],
        "configuration_digest": config["configuration_digest"],
        "tests": pruebas,
        "summary": comparacion["summary"],
        "estimation_signature_unchanged": True,
        "source_C005_restored_and_verified": True,
        "thresholds_changed": False,
        "reserve_evaluated": False,
        "source_sha256": {str(p.relative_to(RAIZ)): huella_archivo(p) for p in archivos},
    }
    guardar_json_atomico(SALIDA / "estado_fase.json", estado)
    s = comparacion["summary"]
    lineas = [
        "FASE 3 COMPLETADA — PREPARACION DE REFERENCIAS EN BISAGRA",
        "",
        "IMPLEMENTACION",
        "En Fuente: dibujar recuadros con margen sobre soporte físico y pulsar Detectar dentro de los recuadros. Las zonas pueden contener varias perforaciones completas o parciales, en cualquier posición del sensor. La búsqueda utiliza la imagen intacta y no fabrica bordes al recortarla.",
        "Comparar referencias vecinas es opcional. Compara la elegida y hasta dos contiguas con las mismas muestras locales. Conserva la solicitada en empates; muestra la efectiva si cambia. Guarda zonas, referencias comparadas y elección efectiva en proyecto y calibración.",
        "La búsqueda automática habitual conserva sus restricciones. La búsqueda libre necesita declaración física del operador para evitar confundir elementos rectangulares de la escena con perforaciones.",
        "Se conservan las comprobaciones de contraste, ambigüedad, repetibilidad, consenso, ida/vuelta y observabilidad del estimador. No se modificaron umbrales, modelos geométricos ni medidas anteriores.",
        "",
        "EVALUACION ACOTADA",
        "864 cuadros de desarrollo, nueve bobinas, mismos 27 tramos. Las zonas manuales se fijaron antes de evaluar; están en zonas_fisicas.json. Una sola implementación candidata, sin reajustes por resultados. Los 288 cuadros de reserva siguen sin estimador.",
        "La bobina C005 estuvo temporalmente ausente. Tras la restauración indicada por el usuario se verificó el inventario y SHA-256; el control recuperó sus 94 aceptados y dos revisiones. Las incidencias quedaron archivadas.",
        "El control reprodujo 735 aceptados, 33 revisiones y 96 sin calibración. La mayor diferencia de las matrices en las esquinas del original fue menor que 0.000001 píxeles. La comparación utiliza una tolerancia numérica de 0.0001 px, no una tolerancia del estimador.",
        "SHA-256 se comprobó en el control de las nueve fuentes. La pasada asistida reutiliza esa verificación y comprueba inventario, tamaño y fecha; el lector los verifica antes y después de cada lectura. Evita otra pasada de hashing de gigabytes.",
        "",
        "RESULTADOS OPERATIVOS",
        "Bobina | aceptados antes/después | referencias antes/después | referencia solicitada/efectiva",
    ]
    for c in comparacion["captures"]:
        lineas.append(
            f"{c['id']} | {c['baseline_accepted']}/{c['assisted_accepted']} | {c['anchors_before']}/{c['anchors_after']} | {c['reference_requested']}/{c['reference_selected']}"
        )
    lineas += [
        "",
        "Total: 737 aceptados, 31 revisiones y 96 sin calibración. Dos aceptaciones adicionales no demuestran por sí mismas dos correcciones mejores.",
        "C077 (santa-super8-001): se preparan dos referencias físicas en lugar de una; se conservan los 96 cuadros aceptados. En sus once cuadros anotados no idénticos a referencia, la mediana RMS normal de bordes baja de 1.79 a 1.54 px y p95 de 2.21 a 1.86 px originales.",
        "C023 y C061: los desacuerdos físicos difíciles permanecen. No se ampliaron tolerancias para hacerlos pasar.",
        "C038: la elegida y sus dos vecinas no consiguen una calibración suficientemente repetible. Se mantienen los 96 cuadros sin medir; no se amplía la búsqueda hasta encontrar un resultado favorable.",
        "",
        "PRECISION Y LIMITES",
        f"25 cuadros anotados aceptados comunes, con cambio de base explícito cuando cambia la referencia: mediana RMS normal {s['paired_baseline_rms_p50_p95_px'][0]:.2f} → {s['paired_assisted_rms_p50_p95_px'][0]:.2f} px originales; p95 {s['paired_baseline_rms_p50_p95_px'][1]:.2f} → {s['paired_assisted_rms_p50_p95_px'][1]:.2f} px.",
        "Siguen seis cuadros con algún borde fuera de la cota operativa de anotación. Son concordancias con contornos, no error verdadero certificado del transporte ni tasa de falsos aceptados. No se afirma superioridad universal.",
        "Es una evaluación de preparación asistida por zonas físicas y referencias locales, no una comparación equivalente de dos modos completamente automáticos. No se certificó mejora de velocidad: almacenamiento, caché, restauración y pruebas concurrentes no estuvieron controlados.",
        "",
        "COMPROBACIONES Y USO",
        f"Suite completa: {pruebas['ejecutadas']} pruebas, cero fallos, errores u omisiones. Incluye zonas interiores, contornos cortados por sensor, recortes que no fabrican perforaciones, referencia dañada, empates, límites, procedencia y recuperación de zonas al abrir un proyecto.",
        "Se inspeccionó la interfaz con controles activos y la referencia solicitada/efectiva visibles (interfaz.png). No se publicó ni empaquetó una versión nueva.",
        "Para usar los cambios, reinicia bisagra y prepara un análisis nuevo. Los análisis existentes conservan sus calibraciones y medidas.",
        "",
        "La siguiente mejora corresponde a separar forma local de perforación y pose física, especialmente C023/C061. Esta fase de preparación queda cerrada; no se añaden excepciones por bobina ni por fase periódica.",
    ]
    (SALIDA / "Informe_fase3.txt").write_text("\n".join(lineas), encoding="utf-8")
    print(
        "VERIFICADO: implementación, procedencia, 864 cuadros y reserva intacta. Pruebas:",
        pruebas["ejecutadas"],
    )


if __name__ == "__main__":
    main()
