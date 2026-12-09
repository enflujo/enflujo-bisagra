"""Translation estimators. Coordinates: x right, y down, analysis pixels."""

import cv2
import numpy as np


def perforation(g, profile):
    """Reject clipped/ambiguous holes; threshold stability is not a probability."""
    h, w = g.shape
    x0, y0, x1, y1 = [int(v * s) for v, s in zip(profile["search_roi"], [w, h, w, h])]
    candidatas = []
    for threshold in (0.45, 0.65, 0.85):
        a = np.uint8(g[y0:y1, x0:x1] > threshold) * 255
        n, labels, stats, centers = cv2.connectedComponentsWithStats(a)
        found = []
        for k in range(1, n):
            x, y, bw, bh, area = stats[k]
            if x <= 1 or y <= 1 or x + bw >= a.shape[1] - 1 or y + bh >= a.shape[0] - 1:
                continue
            wr = profile["hole_width_fraction"]
            hr = profile["hole_height_fraction"]
            ar = profile["hole_aspect_ratio"]
            if not (wr[0] * w < bw < wr[1] * w and hr[0] * h < bh < hr[1] * h):
                continue
            if not (ar[0] < bw / bh < ar[1] and area / (bw * bh) > 0.85):
                continue
            found.append((centers[k] + [x0, y0], [int(x + x0), int(y + y0), int(bw), int(bh)]))
        if len(found) == 1:
            candidatas.append(found[0])
    if len(candidatas) < 3:
        return {"valid": False, "reason": "missing_clipped_or_ambiguous"}
    pts = np.array([c[0] for c in candidatas])
    spread = float(np.max(np.linalg.norm(pts - pts.mean(0), axis=1)))
    return {
        "valid": spread < 1.5,
        "center": pts.mean(0).tolist(),
        "bbox": candidatas[1][1],
        "threshold_spread": spread,
        "confidence": float(np.exp(-spread)),
        "reason": "ok" if spread < 1.5 else "threshold_unstable",
    }


def physical_template(ref, cur, reference_detection, current_detection):
    if not reference_detection["valid"] or not current_detection["valid"]:
        return {"valid": False, "reason": "no_complete_perforation"}
    x, y, w, h = reference_detection["bbox"]
    margin = 8
    x0 = max(0, x - margin)
    y0 = max(0, y - margin)
    x1 = min(ref.shape[1], x + w + margin)
    y1 = min(ref.shape[0], y + h + margin)
    delta = np.array(current_detection["center"]) - reference_detection["center"]
    M = np.float32([[1, 0, delta[0]], [0, 1, delta[1]]])
    # Prealign using the contour, then refine the local physical reference with ECC.
    aligned = cv2.warpAffine(
        cur, M, (cur.shape[1], cur.shape[0]), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP
    )
    a = np.ascontiguousarray(ref[y0:y1, x0:x1])
    b = np.ascontiguousarray(aligned[y0:y1, x0:x1])
    try:
        score, warp = cv2.findTransformECC(
            a,
            b,
            np.eye(2, 3, dtype=np.float32),
            cv2.MOTION_TRANSLATION,
            (cv2.TERM_CRITERIA_COUNT | cv2.TERM_CRITERIA_EPS, 60, 1e-5),
            None,
            5,
        )
        correction = -delta - warp[:, 2]
        ok = score > 0.9 and np.linalg.norm(warp[:, 2]) < 4 and np.all(np.isfinite(correction))
        return {
            "valid": bool(ok),
            "correction": correction.tolist(),
            "confidence": float(score),
            "reason": "ok" if ok else "poor_ecc",
        }
    except cv2.error:
        return {"valid": False, "reason": "ecc_failed"}


def content_phase(ref, cur, roi):
    h, w = ref.shape
    x0, y0, x1, y1 = [int(v * s) for v, s in zip(roi, [w, h, w, h])]
    a = np.ascontiguousarray(ref[y0:y1, x0:x1])
    b = np.ascontiguousarray(cur[y0:y1, x0:x1])
    if min(a.std(), b.std()) < 0.008:
        return {"valid": False, "reason": "low_texture"}
    window = cv2.createHanningWindow((a.shape[1], a.shape[0]), cv2.CV_32F)
    delta, score = cv2.phaseCorrelate(a.copy(), b.copy(), window)
    ok = score > 0.25 and np.linalg.norm(delta) < 80 and np.all(np.isfinite(delta))
    return {
        "valid": bool(ok),
        "correction": (-np.array(delta)).tolist(),
        "confidence": float(score),
        "reason": "content_motion_not_transport" if ok else "poor_phase",
    }


def estimate(ref, cur, profile):
    r = perforation(ref, profile)
    c = perforation(cur, profile)
    contour = {"valid": r["valid"] and c["valid"], "reason": c["reason"]}
    if contour["valid"]:
        contour.update(
            correction=(np.array(r["center"]) - c["center"]).tolist(),
            confidence=min(r["confidence"], c["confidence"]),
        )
    referencias_fisicas = physical_template(ref, cur, r, c)
    content = content_phase(ref, cur, profile["content_roi"])
    hybrid = {"valid": False, "reason": "physical_reference_unavailable"}
    if contour["valid"] and referencias_fisicas["valid"]:
        difference = float(
            np.linalg.norm(np.array(contour["correction"]) - referencias_fisicas["correction"])
        )
        hybrid = {
            "valid": difference < 1.5,
            "reason": "ok" if difference < 1.5 else "physical_estimators_disagree",
            "agreement_pixels": difference,
        }
        if hybrid["valid"]:
            # Same physical observation: agreement is a check, not independent evidence.
            hybrid.update(
                correction=referencias_fisicas["correction"],
                confidence=min(contour["confidence"], referencias_fisicas["confidence"]),
            )
            if content["valid"]:
                hybrid["content_disagreement_pixels"] = float(
                    np.linalg.norm(
                        np.array(content["correction"]) - referencias_fisicas["correction"]
                    )
                )
    return {
        "contour": contour,
        "physical_ecc": referencias_fisicas,
        "content_phase": content,
        "hybrid": hybrid,
    }, c


def matrix_full(correction, scale=4):
    return [
        [1.0, 0.0, float(correction[0] * scale)],
        [0.0, 1.0, float(correction[1] * scale)],
        [0.0, 0.0, 1.0],
    ]


def warp(g, correction):
    return cv2.warpAffine(
        g,
        np.float32([[1, 0, correction[0]], [0, 1, correction[1]]]),
        (g.shape[1], g.shape[0]),
        flags=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_CONSTANT,
    )
