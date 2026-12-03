"""Store canonical copies without clobbering same-name uploads."""

from __future__ import annotations

from pathlib import Path

from PIL import Image

from img_copy_detector.ingest.validate import (
    ALLOWED_SUFFIXES,
    ImageRecord,
    RejectedImage,
    REASONS,
    content_hash,
    decode_image,
    display_name,
    pixel_hash,
)


def ingest_uploads(
    uploads: list[tuple[str, bytes]],
    root: Path,
    *,
    max_file_bytes: int,
    max_pixels: int,
) -> tuple[list[ImageRecord], list[dict]]:
    originals = root / "originals"
    thumbs = root / "thumbnails"
    originals.mkdir(parents=True, exist_ok=True)
    thumbs.mkdir(parents=True, exist_ok=True)
    accepted: list[ImageRecord] = []
    rejected: list[dict] = []
    for index, (filename, payload) in enumerate(uploads):
        shown = display_name(filename)
        suffix = Path(shown).suffix.lower()
        try:
            if suffix not in ALLOWED_SUFFIXES:
                raise RejectedImage(REASONS["ext"])
            if len(payload) > max_file_bytes:
                raise RejectedImage(REASONS["size"])
            image, meta = decode_image(payload, max_pixels)
            digest = content_hash(payload)
            image_id = f"img_{digest[:12]}_{index:02d}"
            original_path = originals / f"{image_id}.png"
            thumb_path = thumbs / f"{image_id}.png"
            image.save(original_path, format="PNG")
            _save_thumb(image, thumb_path)
            accepted.append(
                ImageRecord(
                    image_id=image_id,
                    filename=shown,
                    content_hash=digest,
                    pixel_hash=pixel_hash(image),
                    width=meta["width"],
                    height=meta["height"],
                    orientation_applied=meta["orientation_applied"],
                    alpha_composited=meta["alpha_composited"],
                    original_path=original_path,
                    thumb_path=thumb_path,
                )
            )
        except RejectedImage as exc:
            rejected.append({"filename": shown, "reason": exc.reason})
    return accepted, rejected


def _save_thumb(image: Image.Image, path: Path) -> None:
    thumb = image.copy()
    thumb.thumbnail((320, 320))
    thumb.save(path, format="PNG")
