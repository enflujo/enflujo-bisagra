"""Run the general engine against the frozen real-material regression windows."""

import argparse
import json

import numpy as np

from bisagra.proceso import analizar, registros
from herramientas.investigacion.inspeccionar_capturas import OUT, ROOTS, dump


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs-dir", default="bisagra_v02_final")
    args = parser.parse_args()
    windows = json.loads((OUT / "experiment_summary.json").read_text(encoding="utf-8"))
    dest = OUT / args.runs_dir
    calibrations = OUT / "bisagra_v02"
    summaries = []
    for w in windows:
        root = next(r for r in ROOTS if r.name == w["scan"])
        cal = calibrations / ("calibration_a2" if root == ROOTS[0] else "calibration_b")
        run = dest / (root.name + f"_{w['start']:05d}")
        result = analizar(root, cal, run, w["start"], w["frames"], reanudar=run.exists())
        old = json.loads(
            (OUT / root.name / f"window_{w['start']:05d}" / "transforms.json").read_text(
                encoding="utf-8"
            )
        )["registros"]
        byname = {r["source"]["file"]: r for r in old}
        new = list(registros(run))
        points = []
        for r in new:
            prior = byname[r["source"]["name"]]
            if r["status"] == "accepted" and prior["detection"]["valid"]:
                p = np.array([*np.multiply(prior["detection"]["center"], 4), 1])
                points.append((np.array(r["matrix_source_to_reference_original"]) @ p)[:2])
        row = {
            "scan": root.name,
            "start": w["start"],
            "old_accepted": w["methods"]["hybrid"]["accepted"],
            "new_accepted": result["accepted"],
            "frames": w["frames"],
            "common_centroid_observations": len(points),
        }
        if len(points) > 1:
            p = np.array(points)
            row["centroid_consistency_rms_original_px"] = float(
                np.sqrt(np.mean(np.sum((p - p.mean(0)) ** 2, axis=1)))
            )
        reasons = {}
        for r in new:
            if r["status"] != "accepted":
                reason = r["reason"]
                reasons[reason] = reasons.get(reason, 0) + 1
        row["review_reasons"] = reasons
        summaries.append(row)
    dump(dest / "benchmark_summary.json", summaries)
    print(
        json.dumps(
            {
                "frames": sum(r["frames"] for r in summaries),
                "old_accepted": sum(r["old_accepted"] for r in summaries),
                "new_accepted": sum(r["new_accepted"] for r in summaries),
            }
        ),
        flush=True,
    )


if __name__ == "__main__":
    main()
