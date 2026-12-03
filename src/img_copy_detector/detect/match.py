"""Find one similar duplicate region, including a locally magnified patch."""

from __future__ import annotations

import numpy as np
import cv2

from img_copy_detector.detect.classify import similarity_parts, tier_for
from img_copy_detector.detect.region import ratio, region_from_points


def _ratio_pairs(
    desc_a: np.ndarray,
    desc_b: np.ndarray,
    nn_ratio: float,
    min_keep: int,
) -> list[tuple[int, int]]:
    if desc_a is None or desc_b is None or len(desc_a) < 2 or len(desc_b) < 2:
        return []
    matcher = cv2.BFMatcher(cv2.NORM_L2)
    forward = _good(matcher.knnMatch(desc_a, desc_b, k=2), nn_ratio)
    backward = _good(matcher.knnMatch(desc_b, desc_a, k=2), nn_ratio)
    mutual_pairs = {(train, query) for query, train in backward}
    mutual = [(query, train) for query, train in forward if (query, train) in mutual_pairs]
    if len(mutual) >= min_keep:
        return mutual
    return forward


def _good(pairs: list, nn_ratio: float) -> list[tuple[int, int]]:
    kept: list[tuple[int, int]] = []
    for pair in pairs:
        if len(pair) < 2:
            continue
        best, second = pair
        if best.distance < nn_ratio * second.distance:
            kept.append((best.queryIdx, best.trainIdx))
    return kept


def match_features(
    points_a: np.ndarray,
    desc_a: np.ndarray | None,
    points_b: np.ndarray,
    desc_b: np.ndarray | None,
    *,
    size_a: tuple[int, int],
    size_b: tuple[int, int],
    scale_a: tuple[float, float],
    scale_b: tuple[float, float],
    params: dict,
    seed: int = 0,
) -> dict | None:
    if desc_a is None or desc_b is None:
        return None
    pairs = _ratio_pairs(desc_a, desc_b, float(params["nn_ratio"]), int(params["min_inliers"]))
    min_inliers = int(params["min_inliers"])
    if len(pairs) < min_inliers:
        return None
    src = np.float32([points_a[i] for i, _ in pairs])
    dst = np.float32([points_b[j] for _, j in pairs])
    if hasattr(cv2, "setRNGSeed"):
        cv2.setRNGSeed(int(seed) % (2**31 - 1))
    matrix, inliers = cv2.estimateAffinePartial2D(
        src,
        dst,
        method=cv2.RANSAC,
        ransacReprojThreshold=float(params["ransac_reproj_px"]),
        maxIters=3000,
        confidence=0.99,
        refineIters=10,
    )
    if matrix is None or inliers is None:
        return None
    mask = inliers.reshape(-1).astype(bool)
    count = int(mask.sum())
    if count < min_inliers:
        return None
    projected = cv2.transform(src[mask].reshape(-1, 1, 2), matrix).reshape(-1, 2)
    error = np.linalg.norm(projected - dst[mask], axis=1)
    median = float(np.median(error)) if len(error) else 999.0
    if median > float(params["ransac_reproj_px"]) * 2:
        return None
    original_matrix = _to_original(matrix, scale_a, scale_b)
    pts_a = src[mask] * np.array(scale_a, dtype=np.float32)
    pts_b = dst[mask] * np.array(scale_b, dtype=np.float32)
    region_a = region_from_points(pts_a, size_a[0], size_a[1])
    region_b = region_from_points(pts_b, size_b[0], size_b[1])
    if region_a is None or region_b is None:
        return None
    ratio_a = ratio(region_a["area"], size_a[0], size_a[1])
    ratio_b = ratio(region_b["area"], size_b[0], size_b[1])
    scale, angle = similarity_parts(original_matrix.tolist())
    return {
        "transform": "similarity",
        "tier": tier_for(count, median, params),
        "matrix": original_matrix.tolist(),
        "scale": scale,
        "angle": angle,
        "ratio_a": ratio_a,
        "ratio_b": ratio_b,
        "score_ratio": min(ratio_a, ratio_b),
        "bbox_a": region_a["bbox"],
        "bbox_b": region_b["bbox"],
        "polygon_a": region_a["polygon"],
        "polygon_b": region_b["polygon"],
        "inliers": count,
        "inlier_ratio": count / len(pairs),
        "reproj_median_px": median,
    }


def _to_original(matrix: np.ndarray, scale_a: tuple[float, float], scale_b: tuple[float, float]) -> np.ndarray:
    """Map original-A pixels into original-B pixels."""
    linear = np.asarray(matrix, dtype=np.float64)
    full = np.vstack([linear, [0.0, 0.0, 1.0]])
    inv_a = np.diag([1.0 / scale_a[0], 1.0 / scale_a[1], 1.0])
    to_b = np.array(
        [[scale_b[0], 0.0, 0.0], [0.0, scale_b[1], 0.0], [0.0, 0.0, 1.0]],
        dtype=np.float64,
    )
    composed = to_b @ full @ inv_a
    return composed[:2, :]


def correspondences(
    points_a: np.ndarray,
    desc_a: np.ndarray | None,
    points_b: np.ndarray,
    desc_b: np.ndarray | None,
    *,
    nn_ratio: float,
    min_keep: int,
) -> tuple[np.ndarray, np.ndarray]:
    pairs = _ratio_pairs(desc_a, desc_b, nn_ratio, min_keep) if desc_a is not None and desc_b is not None else []
    if len(pairs) < 4:
        empty = np.zeros((0, 2), dtype=np.float32)
        return empty, empty
    src = np.float32([points_a[i] for i, _ in pairs])
    dst = np.float32([points_b[j] for _, j in pairs])
    return src, dst


def match_mirror(
    points_a: np.ndarray,
    desc_a: np.ndarray | None,
    branches: list[tuple[str, np.ndarray, np.ndarray | None]],
    *,
    size_a: tuple[int, int],
    size_b: tuple[int, int],
    scale_a: tuple[float, float],
    scale_b: tuple[float, float],
    params: dict,
    seed: int = 0,
) -> dict | None:
    """Match original A against B's flipped descriptors. Boxes stay on the unflipped images."""
    best: dict | None = None
    for offset, (mode, points_b, desc_b) in enumerate(branches):
        hit = match_features(
            points_a,
            desc_a,
            points_b,
            desc_b,
            size_a=size_a,
            size_b=size_b,
            scale_a=scale_a,
            scale_b=scale_b,
            params=params,
            seed=seed + offset + 1,
        )
        if hit is None:
            continue
        placed = _unflip_side_b(hit, size_b[0], size_b[1], mode)
        if placed is None:
            continue
        if best is None or placed["inliers"] > best["inliers"]:
            best = placed
    return best


def _unflip_side_b(hit: dict, width: int, height: int, mode: str) -> dict | None:
    polygon = _reflect(np.array(hit["polygon_b"], dtype=np.float64), width, height, mode)
    region = region_from_points(polygon, width, height)
    if region is None:
        return None
    placed = dict(hit)
    placed["transform"] = "mirror"
    placed["mirror"] = mode
    placed["polygon_b"] = region["polygon"]
    placed["bbox_b"] = region["bbox"]
    placed["ratio_b"] = ratio(region["area"], width, height)
    placed["score_ratio"] = min(placed["ratio_a"], placed["ratio_b"])
    return placed


def _reflect(points: np.ndarray, width: int, height: int, mode: str) -> np.ndarray:
    reflected = np.array(points, dtype=np.float64, copy=True)
    if mode == "horizontal":
        reflected[:, 0] = (width - 1) - reflected[:, 0]
    else:
        reflected[:, 1] = (height - 1) - reflected[:, 1]
    return reflected
