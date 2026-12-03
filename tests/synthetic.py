"""Deterministic pictures for the similarity matcher."""

from __future__ import annotations

import io

import cv2
import numpy as np
from PIL import Image


def textured(width: int, height: int, seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    image = np.zeros((height, width, 3), dtype=np.uint8)
    yy, xx = np.indices((height, width))
    image[:, :, 0] = (xx * 3 + seed * 17) % 256
    image[:, :, 1] = (yy * 5 + 30) % 256
    image[:, :, 2] = ((xx + yy) * 2) % 256
    for _ in range(36):
        color = tuple(int(channel) for channel in rng.integers(0, 255, size=3))
        center = (int(rng.integers(0, width)), int(rng.integers(0, height)))
        cv2.circle(image, center, int(rng.integers(6, 22)), color, -1)
        start = (int(rng.integers(0, width)), int(rng.integers(0, height)))
        end = (int(rng.integers(0, width)), int(rng.integers(0, height)))
        cv2.line(image, start, end, color, 2)
    return image


def magnified_pair() -> tuple[np.ndarray, np.ndarray, list[int], list[int]]:
    base = textured(720, 540, 1)
    x0, y0, side = 160, 120, 180
    crop = base[y0 : y0 + side, x0 : x0 + side]
    enlarged = cv2.resize(crop, (side * 2, side * 2), interpolation=cv2.INTER_CUBIC)
    other = textured(640, 640, 9)
    other[40 : 40 + side * 2, 70 : 70 + side * 2] = enlarged
    return base, other, [x0, y0, x0 + side, y0 + side], [70, 40, 70 + side * 2, 40 + side * 2]


def png_bytes(image: np.ndarray) -> bytes:
    buffer = io.BytesIO()
    Image.fromarray(image).save(buffer, format="PNG")
    return buffer.getvalue()


def box_iou(left: list[int], right: list[int]) -> float:
    x0 = max(left[0], right[0])
    y0 = max(left[1], right[1])
    x1 = min(left[2], right[2])
    y1 = min(left[3], right[3])
    inter = max(0, x1 - x0) * max(0, y1 - y0)
    area_left = max(0, left[2] - left[0]) * max(0, left[3] - left[1])
    area_right = max(0, right[2] - right[0]) * max(0, right[3] - right[1])
    union = area_left + area_right - inter
    if union <= 0:
        return 0.0
    return inter / union
