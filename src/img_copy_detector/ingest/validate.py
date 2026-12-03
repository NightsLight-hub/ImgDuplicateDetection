"""Decode uploads into a canonical RGB image."""

from __future__ import annotations

import hashlib
import io
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps, UnidentifiedImageError

ALLOWED_SUFFIXES = {".jpg", ".jpeg", ".png"}
ALLOWED_FORMATS = {"JPEG", "PNG"}
REASONS = {
    "empty": "文件为空",
    "ext": "格式不支持",
    "decode": "无法解码",
    "format": "格式不支持",
    "size": "超过大小限制",
    "pixels": "超过像素限制",
    "frames": "格式不支持",
}


class RejectedImage(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass
class ImageRecord:
    image_id: str
    filename: str
    content_hash: str
    pixel_hash: str
    width: int
    height: int
    orientation_applied: bool
    alpha_composited: bool
    original_path: Path
    thumb_path: Path
    scale_x: float = 1.0
    scale_y: float = 1.0
    keypoints: np.ndarray | None = field(default=None, repr=False)
    descriptors: np.ndarray | None = field(default=None, repr=False)

    def relocate(self, old_root: Path, new_root: Path) -> None:
        self.original_path = new_root / self.original_path.relative_to(old_root)
        self.thumb_path = new_root / self.thumb_path.relative_to(old_root)

    def to_manifest(self) -> dict:
        return {
            "image_id": self.image_id,
            "filename": self.filename,
            "content_hash": self.content_hash,
            "pixel_hash": self.pixel_hash,
            "width": self.width,
            "height": self.height,
            "orientation_applied": self.orientation_applied,
            "alpha_composited": self.alpha_composited,
            "scale_x": self.scale_x,
            "scale_y": self.scale_y,
            "status": "ok",
        }


def display_name(filename: str | None) -> str:
    name = Path(filename or "image").name
    if name in {"", ".", ".."}:
        return "image.png"
    return name[:180]


def decode_image(payload: bytes, max_pixels: int) -> tuple[Image.Image, dict]:
    if not payload:
        raise RejectedImage(REASONS["empty"])
    try:
        with Image.open(io.BytesIO(payload)) as incoming:
            incoming.load()
            if getattr(incoming, "n_frames", 1) > 1:
                raise RejectedImage(REASONS["frames"])
            fmt = (incoming.format or "").upper()
            if fmt == "MPO":
                fmt = "JPEG"
            if fmt not in ALLOWED_FORMATS:
                raise RejectedImage(REASONS["format"])
            orientation = 1
            exif = incoming.getexif()
            if exif:
                orientation = int(exif.get(274, 1) or 1)
            upright = ImageOps.exif_transpose(incoming)
            alpha = upright.mode in {"RGBA", "LA"} or (
                upright.mode == "P" and "transparency" in upright.info
            )
            if alpha:
                rgba = upright.convert("RGBA")
                canvas = Image.new("RGB", rgba.size, (0, 0, 0))
                canvas.paste(rgba, mask=rgba.getchannel("A"))
                image = canvas
            else:
                image = upright.convert("RGB")
    except RejectedImage:
        raise
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise RejectedImage(REASONS["decode"]) from exc
    width, height = image.size
    if width < 2 or height < 2 or width * height > max_pixels:
        raise RejectedImage(REASONS["pixels"] if width * height > max_pixels else REASONS["decode"])
    return image, {
        "orientation_applied": orientation not in {0, 1},
        "alpha_composited": alpha,
        "width": width,
        "height": height,
    }


def pixel_hash(image: Image.Image) -> str:
    array = np.asarray(image, dtype=np.uint8)
    digest = hashlib.sha256()
    digest.update(np.int32(array.shape[1]).tobytes())
    digest.update(np.int32(array.shape[0]).tobytes())
    digest.update(array.tobytes())
    return digest.hexdigest()


def content_hash(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()
