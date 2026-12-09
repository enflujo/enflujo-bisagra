"""Short real-DNG validation using saved estimates, without running registro."""

import copy
import time
from pathlib import Path

from bisagra.entrada_salida import guardar_json_atomico, huella_archivo, huella_datos
from bisagra_escritorio import exportacion as ex
from bisagra_escritorio.puente_resolve import escribir_prueba


def main():
    base = Path(__file__).resolve().parent
    out = base / "results" / ("desktop_export_validation_" + time.strftime("%Y%m%d_%H%M%S"))
    out.mkdir()
    informe = {"runs": [], "estimation_recomputed": False}
    # Frozen rows copied only to delimit a 3-frame validation range, with provenance.
    for name in ["a", "b"]:
        run, spec, rows = ex.cargar_analisis(base / "results" / ("desktop_validation_" + name))
        start = next(
            i
            for i in range(len(rows) - 2)
            if all(r["status"] == "accepted" for r in rows[i : i + 3])
        )
        selected = rows[start : start + 3]
        fixture = out / ("sample_" + name) / "analisis_reducido"
        fixture.mkdir(parents=True)
        short = copy.deepcopy(spec)
        short.pop("run_hash")
        short["validation_parent_run_hash"] = spec["run_hash"]
        short["selection"].update(start=selected[0]["ordinal"], count=3)
        short["run_hash"] = huella_datos(short)
        guardar_json_atomico(fixture / "run.json", short)
        guardar_json_atomico(fixture / "batch_000000.json", selected)
        guardar_json_atomico(
            fixture / "progress.json", dict(complete=True, selected=3, processed=3)
        )
        originals = [ex.ruta_verificada(spec["source_root"], r) for r in selected]
        before = {
            str(p): huella_archivo(p)
            for p in [*originals, run / "run.json", *run.glob("batch_*.json")]
        }
        settings = ex.ajustes_iniciales(fixture)
        cases = (
            [("prores4444", dict(crop=[0, 0, 4056, 3040], rotation=0.7))]
            if name == "a"
            else [
                ("prores422hq", dict(crop=[1000, 500, 321, 241], rotation=-1.2)),
                (
                    "h264",
                    dict(crop=[1000, 500, 321, 241], pad_right=1, pad_bottom=1, fps="24000/1001"),
                ),
                ("h264_nvenc", dict(crop=[0, 0, 4056, 3040])),
            ]
        )
        for preset, changes in cases:
            s = {**settings, "preset": preset, **changes}
            dest = out / (name + "_" + preset + ex.CONFIGURACIONES_SALIDA[preset][4])
            tick = time.perf_counter()
            result = ex.exportar_video(fixture, dest, s, lambda n, t: print(n, t, flush=True))
            informe["runs"].append(
                dict(preset=preset, seconds=time.perf_counter() - tick, **result)
            )
        if name == "b":
            informe["prueba_fusion"] = escribir_prueba(
                fixture, out / "fusion_3frame_probe.lua", settings["fps"]
            )
        after = {
            str(p): huella_archivo(p)
            for p in [*originals, run / "run.json", *run.glob("batch_*.json")]
        }
        assert before == after, "Original or frozen analysis changed"
        informe["sources_and_analysis_unchanged_" + name] = before
    guardar_json_atomico(out / "validation.json", informe)
    print("REPORT", out / "validation.json")


if __name__ == "__main__":
    main()
