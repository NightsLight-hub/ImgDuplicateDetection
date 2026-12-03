"""Build the grayscale image used for SIFT."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
from PIL import Image


def load_rgb(path: Path) -> np.ndarray:
    with Image.open(path) as image:
        image.load()
        return np.asarray(image.convert("RGB"), dtype=np.uint8)


def detection_view(rgb: np.ndarray, channel: str, max_edge: int) -> tuple[np.ndarray, float, float]:
    height, width = rgb.shape[:2]
    longest = max(height, width)
    if longest > max_edge:
        factor = max_edge / longest
        detect = cv2.resize(
            rgb,
            (max(1, int(round(width * factor))), max(1, int(round(height * factor)))),
            interpolation=cv2.INTER_AREA,
        )
    else:
        detect = rgb
    scale_x = width / detect.shape[1]
    scale_y = height / detect.shape[0]
    if channel == "green":
        gray = detect[:, :, 1]
    else:
        gray = cv2.cvtColor(detect, cv2.COLOR_RGB2GRAY)
    return gray, float(scale_x), float(scale_y)
