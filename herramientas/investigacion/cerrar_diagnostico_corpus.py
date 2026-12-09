"""Verifica y resume la fase independiente sin tocar fuentes o motor."""

import json
from pathlib import Path

import numpy as np

from bisagra.entrada_salida import guardar_json_atomico, huella_archivo, huella_datos
from bisagra_escritorio.estabilizacion import firma_estimacion

from .diagnosticar_corpus import CORPUS, SALIDA, cruce_perfil, seleccion_fija


def main():
    seleccion = seleccion_fija()
    anotacion = json.loads((SALIDA / "anotaciones.json").read_text(encoding="utf-8"))
    medidas = json.loads((SALIDA / "mediciones_independientes.json").read_text(encoding="utf-8"))
    normales = json.loads((SALIDA / "comparacion_normales.json").read_text(encoding="utf-8"))
    controles = json.loads((SALIDA / "controles_sinteticos.json").read_text(encoding="utf-8"))
    entorno = json.loads((CORPUS / "linea_base/entorno.json").read_text(encoding="utf-8"))
    assert sum(len(c["frames"]) for c in seleccion["captures"]) == 48
    for doc, clave in (
        (seleccion, "selection_digest"),
        (anotacion, "annotation_digest"),
        (medidas, "measurement_digest"),
    ):
        copia = dict(doc)
        esperado = copia.pop(clave)
        assert huella_datos(copia) == esperado
    assert firma_estimacion() == entorno["engine_signature"]
    for identificador in ("C026", "C039", "C085"):
        assert not (CORPUS / "linea_base" / identificador).exists()
    for fraccion in (0.35, 0.5, 0.65):
        assert cruce_perfil(np.ones(100), 1, fraccion) is None
        assert (
            cruce_perfil(np.r_[np.zeros(20), np.ones(15), np.zeros(15), np.ones(30)], 1, fraccion)
            is None
        )
        assert cruce_perfil(np.r_[np.zeros(40), np.ones(40)], 1, fraccion) is not None
    errores = [abs(e["error_original_px"]) for t in controles["tests"] for e in t["errors"]]
    assert len(errores) == 57 and max(errores) < anotacion["method"]["annotation_floor_original_px"]
    for captura in normales["captures"]:
        for f in captura["frames"]:
            if f["self_reference"] and f["normal_rms_original_px"] is not None:
                assert f["normal_rms_original_px"] < 1e-4
    bandas = [b for c in medidas["captures"] for f in c["frames"] for b in f["edges"]]
    raiz = Path(__file__).resolve().parents[2]
    cambios_externos = [
        rel for rel, h in entorno["code_sha256"].items() if huella_archivo(raiz / rel) != h
    ]
    resumen = {
        "phase": "diagnostico_48_complete",
        "frames_selected": 48,
        "frames_with_profile_annotations": 36,
        "frames_without_reference_pose": 12,
        "edge_bands_attempted": len(bandas),
        "edge_bands_measured": sum(b["valid"] for b in bandas),
        "edge_bands_unmeasured": sum(not b["valid"] for b in bandas),
        "accepted_nonreference_evaluated": 25,
        "frames_with_edge_disagreement": normales["summary"][
            "frames_with_edge_disagreement_beyond_operational_bound"
        ],
        "synthetic_checks": 57,
        "synthetic_max_error_original_px": max(errores),
        "true_pose_error_certified": False,
        "estimation_signature_unchanged": True,
        "engine_modifications_by_this_task": False,
        "external_changes_observed": cambios_externos,
        "reserve_used_for_estimation": False,
        "iterations_of_engine_changes": 0,
        "diagnostic_scripts_sha256": {
            p.name: huella_archivo(p)
            for p in [
                Path(__file__),
                raiz / "herramientas/investigacion/diagnosticar_corpus.py",
                raiz / "herramientas/investigacion/comparar_mediciones_corpus.py",
            ]
        },
    }
    resumen["C038_visual_annotations"] = {
        str(f["ordinal"]): (
            "Contorno ambiguo en referencia 100; no se anota una pose."
            if f["ordinal"] == 100
            else "Fragmentos de contorno visibles; sin pose relativa certificada a la referencia 100."
        )
        for c in seleccion["captures"]
        if c["id"] == "C038"
        for f in c["frames"]
    }
    guardar_json_atomico(SALIDA / "estado_fase.json", resumen)
    lineas = [
        "FASE 2 COMPLETADA — DIAGNOSTICO ACOTADO DE 48 CUADROS",
        "",
        "Se conserva el corpus de 864 cuadros de desarrollo y 288 de reserva. Se estudiaron doce cuadros de C023, C061, C038 y C077; no se reajustó el motor ni se ejecutó la reserva.",
        "",
        "METODO Y PRECISION",
        "Selección fijada antes de medir, con nombres, índices y SHA-256. Bandas anotadas por inspección de referencias nativas con retícula; perfiles de intensidad y rectas robustas en tres niveles, sin plantillas, correlaciones, ECC ni detectores de producción para localizar esos bordes.",
        "36 cuadros tienen bandas medibles: 228 intentadas, 219 medidas y 9 sin cruce inequívoco. Los doce cuadros de C038 quedan documentados sin pose de referencia inequívoca; no se fabricaron puntos.",
        "Son anotaciones asistidas por perfiles, no 48 anotaciones humanas de precisión certificada. Se mide sobre el promedio Bayer verde nativo y se transforma a coordenadas originales. Cota operativa mínima de 2 px originales, ampliada según dispersión y daño; no es un intervalo estadístico calibrado.",
        f"57 comprobaciones de traslación conocida: máximo {max(errores):.3f} px originales, todos dentro del mínimo operativo de 2 px. Verifican el instrumento, no la verdad del movimiento original.",
        "La métrica principal es la distancia normal a los bordes, dentro de las bandas anotadas, guardada en comparacion_normales.json. La comparación inicial de vértices virtuales queda como diagnóstico secundario: extrapolar rectas cortas no sirve para certificar precisión.",
        "",
        "CAUSAS COMPROBADAS",
        "C077 / santa-super8-001: la perforación inferior está en x=0.322, y=0.652 normalizados. El filtro de franjas del sensor la descarta antes de calibrarla. El motor solo propone una referencia; una ROI manual física permite calibrar la inferior y reconocerla en 12/12 cuadros con los ajustes vigentes. Es una omisión de propuesta espacial, no incapacidad del seguimiento.",
        "C038 / santa-8mm-007: la referencia 100 presenta daño y un contorno mínimo y ambiguo. Su propuesta mide solo 33 x 82 píxeles de análisis, frente a fragmentos mayores en otros cuadros seleccionados. El fallo con esa referencia no demuestra que toda la bobina sea inestabilizable. No se sustituyó la referencia de la línea base.",
        "C023 / jacobo/16mm: en los cuatro rechazados inspeccionados, plantillas y perfiles concuerdan con mediana de 0.207 px y máximo de 2.026 px originales. El desacuerdo entre regiones se observa independientemente: en ordinal 89, el borde vertical superior se desplaza -13.53 px y el inferior +9.52 px. En ordinal 92, los bordes horizontales se desplazan +13.03 y +25.40 px. Una única traslación no explica ambos; no parece un simple máximo espurio de correlación.",
        "C061 / santa-pathe-001: hay también diferencias entre regiones. En ordinal 104, el desplazamiento horizontal es aproximadamente -18 px arriba y -8 px abajo. Los bordes horizontales presentan más irregularidad, suciedad y dispersión; seis bandas no se pudieron medir. No se atribuye el ángulo entre regiones a giro real sin evidencia local adicional.",
        "",
        "ACEPTACION Y EXACTITUD",
        "Se contrastaron 25 cuadros aceptados diferentes de su propia referencia. Seis tienen al menos un borde fuera de la cota operativa, varios con excedentes pequeños. No equivalen a seis correcciones falsas certificadas.",
        "RMS normal por cuadro en píxeles originales, mediana / p95: C023 2.34 / 3.42; C061 3.90 / 4.46; C077 1.79 / 2.21. Son concordancias con bordes anotados, no error absoluto de pose ni garantía sobre toda una bobina.",
        "Entre fotogramas pueden aparecer perforaciones físicamente distintas. Su forma y separación pueden variar. Estas anotaciones no separan por sí solas en todos los casos giro, punzonado, deformación y sesgo óptico. No se certificó tasa de falsos aceptados ni precisión angular.",
        "",
        "DECISION DE DESARROLLO",
        "Primera mejora general: preparar referencias sin excluirlas por posición absoluta en el sensor, y evaluar opciones locales cerca de la referencia elegida conservando su procedencia y la elección efectiva.",
        "No basta con borrar el filtro posicional: C038 también produce propuestas sobre elementos de la escena. La identidad física debe quedar confirmada por zonas de soporte declaradas o verificadas; un rectángulo persistente no basta.",
        "No aumentar tolerancias para que pasen C023/C061. Separar forma y pose y exigir evidencia angular local antes de añadir giro. No crear reglas por bobina, ordinal o fase periódica.",
        "Esta fase se cierra con 48 cuadros. No se amplía el diagnóstico ni se convierte en una búsqueda abierta. Una siguiente implementación tendrá un objetivo de calibración, máximo dos ciclos y comparación sobre los mismos 864 cuadros; la reserva se conserva hasta una versión candidata.",
        "",
        "PROCEDENCIA Y COMPROBACIONES",
        "Firmas de selección, anotación y mediciones verificadas; controles negativos de contraste y cruces ambiguos; controles de traslación y referencias identidad correctos. La firma del código de estimación coincide con la línea base.",
        "Se detectaron cambios externos en dos archivos de interfaz durante esta fase: "
        + ", ".join(cambios_externos)
        + ". Se conservaron. No afectan a los lectores y estimadores utilizados en este diagnóstico.",
        "",
        "Archivos: seleccion.json, anotaciones.json, mediciones_independientes.json, comparacion_normales.json, localizacion_rechazados.json, diagnostico_deteccion.json, controles_sinteticos.json y las láminas de revisión.",
    ]
    (SALIDA / "Informe_fase2.txt").write_text("\n".join(lineas), encoding="utf-8")
    print(json.dumps(resumen, ensure_ascii=False))


if __name__ == "__main__":
    main()
