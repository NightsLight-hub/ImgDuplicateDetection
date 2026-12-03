"""Duplicate area from inlier geometry, not from the red rectangle."""

from __future__ import annotations

import numpy as np
import cv2


def region_from_points(points: np.ndarray, width: int, height: int) -> dict | None:
    if points.size == 0:
        return None
    pts = np.asarray(points, dtype=np.float64).reshape(-1, 2)
    pts[:, 0] = np.clip(pts[:, 0], 0, max(0, width - 1))
    pts[:, 1] = np.clip(pts[:, 1], 0, max(0, height - 1))
    unique = np.unique(np.round(pts).astype(np.int32), axis=0)
    if len(unique) < 3:
        return None
    hull = cv2.convexHull(unique)
    mask = np.zeros((height, width), dtype=np.uint8)
    cv2.fillConvexPoly(mask, hull, 1)
    area = float(np.count_nonzero(mask))
    if area <= 0:
        return None
    x, y, box_w, box_h = cv2.boundingRect(hull)
    polygon = hull.reshape(-1, 2).astype(float)
    return {
        "area": area,
        "bbox": [int(x), int(y), int(x + box_w), int(y + box_h)],
        "polygon": polygon.tolist(),
    }


def ratio(area: float, width: int, height: int) -> float:
    total = width * height
    if total <= 0:
        return 0.0
    return float(area) / float(total)
