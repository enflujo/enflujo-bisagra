"""Comparación visual y comprobaciones que no intervienen en el estimador."""

import argparse
import json
import os
import shutil
import threading
from pathlib import Path

import cv2
import numpy as np

from bisagra.entrada_salida import guardar_json_atomico
from bisagra.proceso import cargar_calibracion, registros
from bisagra_escritorio.motor import Video

from .rotacion_densa import desplazamiento_observado


def vector_pared(imagen, ancla, delta):
    if delta is None:
        return None
    x, y, w, h = ancla["visible_hole_box"]
    x += delta[0]
    y += delta[1]
    puntos = []
    for fila in range(max(2, round(y + h * 0.3)), min(imagen.shape[0] - 2, round(y + h * 0.7)), 2):
        perfil = np.median(imagen[fila - 2 : fila + 3], axis=0)
        d = np.gradient(cv2.GaussianBlur(perfil.reshape(1, -1), (5, 1), 0.8).ravel())
        izq = max(2, round(x) - 9)
        der = min(imagen.shape[1] - 2, round(x) + 10)
        if der <= izq:
            continue
        j = izq + int(np.argmax(d[izq:der]))
        a, b, c = d[j - 1 : j + 2]
        den = a - 2 * b + c
        if d[j] < 0.015 or abs(den) < 1e-10:
            continue
        puntos.append([fila, j + float(np.clip(0.5 * (a - c) / den, -0.5, 0.5))])
    if len(puntos) < 15:
        return None
    p = np.array(puntos)
    bueno = np.ones(len(p), bool)
    for _ in range(3):
        ajuste = np.polyfit(p[bueno, 0], p[bueno, 1], 1)
        errores = np.abs(np.polyval(ajuste, p[:, 0]) - p[:, 1])
        nuevo = errores < max(0.3, 3 * np.median(errores))
        if nuevo.sum() < 15:
            return None
        bueno = nuevo
    if np.median(errores[bueno]) > 0.5:
        return None
    return np.array([ajuste[0], 1.0])


def diferencia_angular(a, b):
    return float(np.degrees(np.arctan2(a[0] * b[1] - a[1] * b[0], np.dot(a, b))))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--inicio", type=int, default=470)
    parser.add_argument("--cantidad", type=int, default=21)
    args = parser.parse_args()
    cv2.setNumThreads(1)
    raiz = Path(__file__).resolve().parents[1]
    carpeta = (
        raiz
        / f"results/estudio_rotacion_sin_overscan/tramo_{args.inicio}_{args.inicio + args.cantidad - 1}"
    )
    base = raiz / "results/desktop/castle_geometria_fisica_20261130_final"
    originales = {r["ordinal"]: r for r in registros(base / "analysis")}
    nuevas = {
        r["ordinal"]: r for r in json.loads((carpeta / "poses.json").read_text(encoding="utf-8"))
    }
    resumen = json.loads((carpeta / "resumen.json").read_text(encoding="utf-8"))
    cal, _, ref, _ = cargar_calibracion(base / "calibration")
    indices = sorted(nuevas)
    with np.load(carpeta / "imagenes.npz") as archivo:
        frames = {i: archivo[f"f{i:05}"].copy() for i in indices}
    paredes = []
    escena = []
    direccion = resumen["direction"]
    for i, j in zip(indices, indices[1:]):
        if direccion["valid"]:
            desde = direccion["from_anchor"]
            hasta = direccion["to_anchor"]
            v = vector_pared(
                frames[i],
                cal["anchors"][desde],
                desplazamiento_observado(originales[i]["anchors"][desde]),
            )
            w = vector_pared(
                frames[j],
                cal["anchors"][hasta],
                desplazamiento_observado(originales[j]["anchors"][hasta]),
            )
            if v is not None and w is not None:
                dato = {"previous": i, "frame": j}
                for etiqueta, filas in [("baseline", originales), ("candidate", nuevas)]:
                    u = np.asarray(filas[i]["matrix"])[:2, :2] @ v
                    t = np.asarray(filas[j]["matrix"])[:2, :2] @ w
                    dato[etiqueta] = diferencia_angular(u, t)
                paredes.append(dato)
        prev = np.uint8(np.clip(frames[i], 0, 1) ** (1 / 2.2) * 255)
        act = np.uint8(np.clip(frames[j], 0, 1) ** (1 / 2.2) * 255)
        mascara = np.zeros_like(prev)
        H, W = prev.shape
        mascara[round(0.26 * H) : round(0.80 * H), round(0.18 * W) : round(0.68 * W)] = 255
        p = cv2.goodFeaturesToTrack(prev, 180, 0.02, 10, mask=mascara)
        if p is None:
            continue
        q, ok, _ = cv2.calcOpticalFlowPyrLK(prev, act, p, None, winSize=(31, 31), maxLevel=3)
        vuelta, okv, _ = cv2.calcOpticalFlowPyrLK(act, prev, q, None, winSize=(31, 31), maxLevel=3)
        conservar = (
            (ok.ravel() > 0)
            & (okv.ravel() > 0)
            & (np.linalg.norm(vuelta.reshape(-1, 2) - p.reshape(-1, 2), axis=1) < 0.5)
        )
        if conservar.sum() < 20:
            continue
        a = p.reshape(-1, 2)[conservar]
        b = q.reshape(-1, 2)[conservar]
        m, inliers = cv2.estimateAffinePartial2D(a, b, method=cv2.RANSAC, ransacReprojThreshold=1.2)
        if m is None or inliers.sum() < 20:
            continue
        a = np.column_stack([a[inliers.ravel() > 0], np.ones(inliers.sum())])
        b = np.column_stack([b[inliers.ravel() > 0], np.ones(inliers.sum())])
        dato = {"previous": i, "frame": j, "features": int(inliers.sum())}
        movimiento = np.vstack([m, [0, 0, 1.0]])
        for etiqueta, filas in [("baseline", originales), ("candidate", nuevas)]:
            u = np.asarray(filas[i]["matrix"])
            v = np.asarray(filas[j]["matrix"])
            relativo = v @ movimiento @ np.linalg.inv(u)
            dato[etiqueta + "_angle_deg"] = float(
                np.degrees(np.arctan2(relativo[1, 0], relativo[0, 0]))
            )
            dato[etiqueta + "_median_motion_original_px"] = (
                np.median((b @ v.T - a @ u.T)[:, :2], axis=0)
                * np.diag(np.asarray(originales[j]["metadata"]["analysis_to_original"]))[:2]
            ).tolist()
        escena.append(dato)

    def rms(valores):
        return float(np.sqrt(np.mean(np.square(valores)))) if valores else None

    metricas = {
        "wall_pairs": len(paredes),
        "wall_orientation_change_rms_deg": {
            k: rms([p[k] for p in paredes]) for k in ["baseline", "candidate"]
        },
        "scene_pairs": len(escena),
        "scene_orientation_change_rms_deg": {
            k: rms([p[k + "_angle_deg"] for p in escena]) for k in ["baseline", "candidate"]
        },
        "scene_motion_rms_original_px": {
            k: [rms([p[k + "_median_motion_original_px"][eje] for p in escena]) for eje in [0, 1]]
            for k in ["baseline", "candidate"]
        },
        "note": "Scene tracking is a diagnostic only; it can include legitimate original camera movement.",
        "wall_measurements": paredes,
        "scene_measurements": escena,
    }
    guardar_json_atomico(carpeta / "validacion.json", metricas)
    os.environ["MPLCONFIGDIR"] = str(raiz / ".mpl-cache")
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, axs = plt.subplots(2, 1, figsize=(11, 7), sharex=True, constrained_layout=True)
    for etiqueta, filas, color in [
        ("Actual", originales, "#bb4348"),
        ("Experimental", nuevas, "#5139bf"),
    ]:
        axs[0].plot(
            indices,
            [
                np.degrees(
                    np.arctan2(
                        filas[i]["matrix_source_to_reference_original"][1][0],
                        filas[i]["matrix_source_to_reference_original"][0][0],
                    )
                )
                for i in indices
            ],
            ".-",
            label=etiqueta,
            color=color,
        )
    for etiqueta, color in [("baseline", "#bb4348"), ("candidate", "#5139bf")]:
        axs[1].plot(
            [d["frame"] for d in paredes],
            [d[etiqueta] for d in paredes],
            ".-",
            label="Actual" if etiqueta == "baseline" else "Experimental",
            color=color,
        )
    axs[0].set_title("Giro aplicado en cada cuadro")
    axs[0].set_ylabel("Grados")
    axs[1].set_title("Comprobación por pendientes del borde de la misma perforación")
    axs[1].set_ylabel("Cambio de orientación entre capturas (°)")
    axs[1].set_xlabel("Índice del fotograma")
    for ax in axs:
        ax.axvline(479, c="gray", lw=0.7, ls=":")
        ax.grid(alpha=0.2)
        ax.legend()
    fig.savefig(carpeta / "comparacion_giro.png", dpi=150)
    plt.close(fig)
    # A separate looped review clip is not used as a native frame-indexed movie.
    hw = {"ffmpeg": shutil.which("ffmpeg"), "encoder": "libx264"}
    video = Video(carpeta / "comparacion_repetida.mp4", (486, 1800), 18, hw, threading.Event())
    muestras = []
    try:
        for repeticion in range(6):
            for i in indices:
                partes = []
                for etiqueta, fila in [
                    ("ORIGINAL", None),
                    ("ACTUAL", originales[i]),
                    ("EXPERIMENTAL", nuevas[i]),
                ]:
                    g = frames[i]
                    if fila is not None:
                        g = cv2.warpAffine(
                            g,
                            np.asarray(fila["matrix"], np.float32)[:2],
                            (ref.shape[1], ref.shape[0]),
                            flags=cv2.INTER_LANCZOS4,
                        )
                    imagen = cv2.cvtColor(
                        cv2.resize(np.uint8(np.clip(g, 0, 1) ** (1 / 2.2) * 255), (600, 450)),
                        cv2.COLOR_GRAY2BGR,
                    )
                    canvas = np.zeros((486, 600, 3), np.uint8)
                    canvas[36:] = imagen
                    texto = f"{etiqueta} | {i:05}.dng | vuelta {repeticion + 1}/6"
                    cv2.putText(
                        canvas,
                        texto,
                        (8, 24),
                        cv2.FONT_HERSHEY_SIMPLEX,
                        0.5,
                        (180, 220, 180) if etiqueta == "EXPERIMENTAL" else (220, 205, 180),
                        1,
                    )
                    partes.append(canvas)
                combinado = np.concatenate(partes, axis=1)
                video.write(combinado)
                if repeticion == 0 and i in [478, 479, 480]:
                    muestras.append(cv2.resize(combinado, (1500, 405)))
        video.close()
    except BaseException:
        video.close(abort=True)
        raise
    cv2.imwrite(
        str(carpeta / "478_480_comparados.png"), np.concatenate(muestras, axis=0)
    ) if muestras else None
    print(
        json.dumps(
            {
                k: v
                for k, v in metricas.items()
                if k not in ["wall_measurements", "scene_measurements"]
            }
        ),
        flush=True,
    )


if __name__ == "__main__":
    main()
