"""Thin-plate spline. It runs on its own, even when a similarity also fits."""

from __future__ import annotations

import numpy as np
from scipy.interpolate import RBFInterpolator

from img_copy_detector.detect.classify import tier_for
from img_copy_detector.detect.match import _reflect, correspondences
from img_copy_detector.detect.region import ratio, region_from_points

_MIN_POINTS = 16
_MAX_POINTS = 80
_TPS_MEDIAN_PX = 8.0


def match_nonrigid(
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
    mirror: str = "none",
) -> dict | None:
    src, dst = correspondences(
        points_a,
        desc_a,
        points_b,
        desc_b,
        nn_ratio=float(params["nn_ratio"]),
        min_keep=int(params["min_inliers"]),
    )
    if len(src) < _MIN_POINTS:
        return None
    src, dst = _spread(_consistent(src, dst), _MAX_POINTS)
    if len(src) < _MIN_POINTS:
        return None
    fit = np.arange(0, len(src), 2)
    hold = np.arange(1, len(src), 2)
    if len(fit) < 10 or len(hold) < 6:
        return None
    try:
        field = RBFInterpolator(src[fit], dst[fit], kernel="thin_plate_spline", smoothing=0.2)
        predicted = field(src[hold])
    except ValueError:
        return None
    error = np.linalg.norm(predicted - dst[hold], axis=1)
    median = float(np.median(error))
    if median > _TPS_MEDIAN_PX or _folds(field, src[fit]):
        return None
    kept = np.concatenate([fit, hold])
    pts_a = src[kept] * np.array(scale_a, dtype=np.float32)
    pts_b = dst[kept] * np.array(scale_b, dtype=np.float32)
    if mirror != "none":
        pts_b = _reflect(pts_b, size_b[0], size_b[1], mirror)
    region_a = region_from_points(pts_a, size_a[0], size_a[1])
    region_b = region_from_points(pts_b, size_b[0], size_b[1])
    if region_a is None or region_b is None:
        return None
    ratio_a = ratio(region_a["area"], size_a[0], size_a[1])
    ratio_b = ratio(region_b["area"], size_b[0], size_b[1])
    controls = _controls(pts_a, pts_b)
    kind = "nonrigid" if mirror == "none" else "mirror_nonrigid"
    return {
        "transform": kind,
        "mirror": mirror,
        "tier": tier_for(len(kept), median, params),
        "matrix": [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]],
        "scale": 1.0,
        "angle": 0.0,
        "ratio_a": ratio_a,
        "ratio_b": ratio_b,
        "score_ratio": min(ratio_a, ratio_b),
        "bbox_a": region_a["bbox"],
        "bbox_b": region_b["bbox"],
        "polygon_a": region_a["polygon"],
        "polygon_b": region_b["polygon"],
        "inliers": int(len(kept)),
        "inlier_ratio": float(len(kept) / len(src)),
        "reproj_median_px": median,
        "controls_a": controls[0],
        "controls_b": controls[1],
    }


def _consistent(src: np.ndarray, dst: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    displacement = dst - src
    cell = 48.0
    keys = np.floor(src / cell).astype(np.int32)
    buckets: dict[tuple[int, int], list[int]] = {}
    for index, key in enumerate(keys):
        buckets.setdefault((int(key[0]), int(key[1])), []).append(index)
    medians = {key: np.median(displacement[indexes], axis=0) for key, indexes in buckets.items()}
    keep: list[int] = []
    for index, key in enumerate(keys):
        key_t = (int(key[0]), int(key[1]))
        neighbors = [
            medians[neighbor]
            for neighbor in (
                (key_t[0] + dx, key_t[1] + dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1)
            )
            if neighbor in medians
        ]
        if not neighbors:
            continue
        local = np.median(np.stack(neighbors), axis=0)
        if float(np.linalg.norm(displacement[index] - local)) <= 14.0:
            keep.append(index)
    if len(keep) < _MIN_POINTS:
        return src, dst
    chosen = np.array(keep)
    return src[chosen], dst[chosen]


def _spread(pair: tuple[np.ndarray, np.ndarray], limit: int) -> tuple[np.ndarray, np.ndarray]:
    src, dst = pair
    if len(src) <= limit:
        return src, dst
    step = int(np.ceil(len(src) / limit))
    return src[::step][:limit], dst[::step][:limit]


def _folds(field: RBFInterpolator, points: np.ndarray) -> bool:
    probe = points[: min(12, len(points))]
    step = 3.0
    base = field(probe)
    dx = field(probe + np.array([step, 0.0])) - base
    dy = field(probe + np.array([0.0, step])) - base
    jacobian_00 = dx[:, 0] / step
    jacobian_01 = dy[:, 0] / step
    jacobian_10 = dx[:, 1] / step
    jacobian_11 = dy[:, 1] / step
    determinant = jacobian_00 * jacobian_11 - jacobian_01 * jacobian_10
    stretch = np.sqrt(jacobian_00**2 + jacobian_10**2)
    # One noisy sample can flip the local derivative. Reject only a widespread fold.
    return bool(float(np.mean(determinant <= 0.05)) >= 0.25 or float(np.median(stretch)) > 4.0)


def _controls(points_a: np.ndarray, points_b: np.ndarray) -> tuple[list, list]:
    step = max(1, int(np.ceil(len(points_a) / 30)))
    chosen_a = np.round(points_a[::step][:30], 1)
    chosen_b = np.round(points_b[::step][:30], 1)
    return chosen_a.tolist(), chosen_b.tolist()
