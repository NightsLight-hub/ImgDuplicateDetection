"""SIFT features with a content-addressed cache."""

from __future__ import annotations

import hashlib
from pathlib import Path

import cv2
import numpy as np

from img_copy_detector import __version__

_SIFT: cv2.SIFT | None = None


def _sift() -> cv2.SIFT:
    global _SIFT
    if _SIFT is None:
        _SIFT = cv2.SIFT_create()
    return _SIFT


def cache_key(pixel_hash: str, channel: str, width: int, height: int, branch: str = "original") -> str:
    material = f"{pixel_hash}|{channel}|{width}|{height}|{branch}|{__version__}|{cv2.__version__}|sift-default"
    return hashlib.sha256(material.encode()).hexdigest()[:32]


def extract(gray: np.ndarray, cache_dir: Path, key: str) -> tuple[np.ndarray, np.ndarray | None]:
    cache_dir.mkdir(parents=True, exist_ok=True)
    path = cache_dir / f"{key}.npz"
    if path.is_file():
        data = np.load(path)
        descriptors = data["descriptors"]
        if descriptors.ndim != 2 or descriptors.shape[0] == 0:
            return data["keypoints"].astype(np.float32), None
        return data["keypoints"].astype(np.float32), descriptors
    keypoints, descriptors = _sift().detectAndCompute(gray, None)
    if not keypoints or descriptors is None:
        points = np.zeros((0, 2), dtype=np.float32)
        desc = np.zeros((0, 128), dtype=np.float32)
    else:
        points = np.array([[kp.pt[0], kp.pt[1]] for kp in keypoints], dtype=np.float32)
        desc = np.asarray(descriptors, dtype=np.float32)
    np.savez(path, keypoints=points, descriptors=desc)
    if desc.shape[0] == 0:
        return points, None
    return points, desc
