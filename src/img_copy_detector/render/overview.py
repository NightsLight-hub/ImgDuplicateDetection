"""Draw the red-box comparison images."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw

from img_copy_detector.render.font import load_font

RED = (220, 38, 38)
HEADER = 64


def render_pair(
    path_a: Path,
    path_b: Path,
    hit: dict,
    *,
    filename_a: str,
    filename_b: str,
    overview_path: Path,
    crop_path: Path,
    aligned_path: Path | None,
) -> dict:
    overview_path.parent.mkdir(parents=True, exist_ok=True)
    crop_path.parent.mkdir(parents=True, exist_ok=True)
    rgb_a = _open_rgb(path_a)
    rgb_b = _open_rgb(path_b)
    _write_overview(rgb_a, rgb_b, hit, filename_a, filename_b, overview_path)
    _write_crop(rgb_a, rgb_b, hit, crop_path)
    wrote_aligned = False
    if aligned_path is not None and _needs_preview(hit):
        aligned_path.parent.mkdir(parents=True, exist_ok=True)
        wrote_aligned = _write_aligned(rgb_a, rgb_b, hit, aligned_path)
    return {"aligned": wrote_aligned}


def _needs_preview(hit: dict) -> bool:
    if hit.get("transform") in {"mirror", "nonrigid", "mirror_nonrigid"}:
        return True
    if hit.get("transform") == "identity":
        return False
    return abs(float(hit.get("scale", 1.0)) - 1.0) >= 0.08 or abs(float(hit.get("angle", 0.0))) >= 3


def _open_rgb(path: Path) -> np.ndarray:
    with Image.open(path) as image:
        image.load()
        return np.asarray(image.convert("RGB"), dtype=np.uint8)


def _fit(image: np.ndarray, max_edge: int) -> tuple[np.ndarray, float]:
    height, width = image.shape[:2]
    longest = max(height, width)
    if longest <= max_edge:
        return image.copy(), 1.0
    factor = max_edge / longest
    resized = cv2.resize(
        image,
        (max(1, int(round(width * factor))), max(1, int(round(height * factor)))),
        interpolation=cv2.INTER_AREA,
    )
    return resized, factor


def _write_overview(
    rgb_a: np.ndarray,
    rgb_b: np.ndarray,
    hit: dict,
    filename_a: str,
    filename_b: str,
    dest: Path,
) -> None:
    view_a, scale_a = _fit(rgb_a, 1400)
    view_b, scale_b = _fit(rgb_b, 1400)
    _paint_geometry(view_a, hit["bbox_a"], hit["polygon_a"], scale_a)
    _paint_geometry(view_b, hit["bbox_b"], hit["polygon_b"], scale_b)
    font = load_font(22)
    small = load_font(18)
    title_a = f"图一  {filename_a}"
    title_b = f"图二  {filename_b}"
    probe = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    column_a = max(view_a.shape[1], int(probe.textlength(title_a, font=font)) + 24)
    column_b = max(view_b.shape[1], int(probe.textlength(title_b, font=font)) + 24)
    gap = 20
    width = column_a + gap + column_b
    height = HEADER + max(view_a.shape[0], view_b.shape[0])
    canvas = Image.new("RGB", (width, height), (28, 28, 28))
    canvas.paste(Image.fromarray(view_a), (0, HEADER))
    canvas.paste(Image.fromarray(view_b), (column_a + gap, HEADER))
    draw = ImageDraw.Draw(canvas)
    draw.text((12, 8), title_a, fill=(255, 255, 255), font=font)
    draw.text((12, 36), f"重复比例 {_pct(hit['ratio_a'])}", fill=(255, 220, 220), font=small)
    right = column_a + gap + 12
    draw.text((right, 8), title_b, fill=(255, 255, 255), font=font)
    draw.text((right, 36), f"重复比例 {_pct(hit['ratio_b'])}", fill=(255, 220, 220), font=small)
    canvas.save(dest, format="PNG")


def _paint_geometry(image: np.ndarray, bbox: list[int], polygon: list, scale: float) -> None:
    x0, y0, x1, y1 = [int(round(v * scale)) for v in bbox]
    cv2.rectangle(image, (x0, y0), (max(x0 + 1, x1 - 1), max(y0 + 1, y1 - 1)), RED, 3)
    if polygon:
        pts = np.array([[p[0] * scale, p[1] * scale] for p in polygon], dtype=np.int32)
        cv2.polylines(image, [pts], isClosed=True, color=RED, thickness=1)


def _write_crop(rgb_a: np.ndarray, rgb_b: np.ndarray, hit: dict, dest: Path) -> None:
    crop_a = _crop(rgb_a, hit["bbox_a"], 8)
    crop_b = _crop(rgb_b, hit["bbox_b"], 8)
    crop_a, _ = _fit(crop_a, 900)
    crop_b, _ = _fit(crop_b, 900)
    _compose_pair(crop_a, crop_b, "局部对照（原图朝向）", "图一", "图二", dest)


def _write_aligned(rgb_a: np.ndarray, rgb_b: np.ndarray, hit: dict, dest: Path) -> bool:
    view_a, scale_a = _fit(rgb_a, 720)
    view_b, scale_b = _fit(rgb_b, 720)
    mirror = hit.get("mirror") or "none"
    title = "配准预览，非原图"
    if mirror == "horizontal":
        view_b = cv2.flip(view_b, 1)
        title = "水平镜像配准预览，非原图"
    elif mirror == "vertical":
        view_b = cv2.flip(view_b, 0)
        title = "垂直镜像配准预览，非原图"
    bbox = hit["bbox_b"]
    if mirror != "none":
        bbox = _flip_bbox(bbox, rgb_b.shape[1], rgb_b.shape[0], mirror)
    if hit.get("controls_a") and hit.get("controls_b"):
        return _write_deform_preview(view_a, view_b, hit, scale_a, scale_b, bbox, title, dest, mirror)
    if hit.get("matrix") is None:
        return False
    matrix = _adapt(np.array(hit["matrix"], dtype=np.float64), scale_a, scale_b)
    warped = cv2.warpAffine(
        view_a,
        matrix,
        (view_b.shape[1], view_b.shape[0]),
        flags=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=(0, 0, 0),
    )
    left = _crop(warped, [value * scale_b for value in bbox], 8)
    right = _crop(view_b, [value * scale_b for value in bbox], 8)
    _compose_pair(left, right, title, "图一校正到图二", "图二对照", dest)
    return True


def _write_deform_preview(view_a, view_b, hit, scale_a, scale_b, bbox, title, dest, mirror) -> bool:
    source = np.array(hit["controls_a"], dtype=np.float64)
    target = np.array(hit["controls_b"], dtype=np.float64)
    original_width = view_b.shape[1] / scale_b
    original_height = view_b.shape[0] / scale_b
    if mirror == "horizontal":
        target[:, 0] = (original_width - 1) - target[:, 0]
    elif mirror == "vertical":
        target[:, 1] = (original_height - 1) - target[:, 1]
    source *= scale_a
    target *= scale_b
    if len(source) < 4:
        return False
    try:
        from scipy.interpolate import RBFInterpolator

        field = RBFInterpolator(target, source, kernel="thin_plate_spline", smoothing=0.5)
        height, width = view_b.shape[:2]
        grid_y, grid_x = np.mgrid[0:height:2, 0:width:2]
        samples = np.column_stack([grid_x.ravel(), grid_y.ravel()])
        mapped = field(samples).reshape(grid_y.shape[0], grid_y.shape[1], 2)
        map_x = cv2.resize(mapped[:, :, 0].astype(np.float32), (width, height))
        map_y = cv2.resize(mapped[:, :, 1].astype(np.float32), (width, height))
        warped = cv2.remap(view_a, map_x, map_y, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT)
    except (ValueError, cv2.error):
        return False
    left = _crop(warped, [value * scale_b for value in bbox], 8)
    right = _crop(view_b, [value * scale_b for value in bbox], 8)
    _compose_pair(left, right, title, "图一校正到图二", "图二对照", dest)
    return True


def _flip_bbox(bbox: list[float], width: int, height: int, mode: str) -> list[float]:
    x0, y0, x1, y1 = bbox
    if mode == "horizontal":
        return [width - 1 - x1, y0, width - 1 - x0, y1]
    return [x0, height - 1 - y1, x1, height - 1 - y0]


def _adapt(matrix: np.ndarray, scale_a: float, scale_b: float) -> np.ndarray:
    linear = matrix[:, :2]
    translation = matrix[:, 2]
    out = np.zeros((2, 3), dtype=np.float32)
    out[:, :2] = (scale_b / scale_a) * linear
    out[:, 2] = scale_b * translation
    return out


def _crop(image: np.ndarray, bbox: list[float], pad: int) -> np.ndarray:
    height, width = image.shape[:2]
    x0 = max(0, int(np.floor(bbox[0])) - pad)
    y0 = max(0, int(np.floor(bbox[1])) - pad)
    x1 = min(width, int(np.ceil(bbox[2])) + pad)
    y1 = min(height, int(np.ceil(bbox[3])) + pad)
    if x1 <= x0 or y1 <= y0:
        return image
    return image[y0:y1, x0:x1]


def _compose_pair(
    left: np.ndarray,
    right: np.ndarray,
    title: str,
    label_left: str,
    label_right: str,
    dest: Path,
) -> None:
    gap = 16
    header = 36
    width = left.shape[1] + gap + right.shape[1]
    height = header + max(left.shape[0], right.shape[0])
    canvas = Image.new("RGB", (width, height), (24, 24, 24))
    canvas.paste(Image.fromarray(left), (0, header))
    canvas.paste(Image.fromarray(right), (left.shape[1] + gap, header))
    draw = ImageDraw.Draw(canvas)
    font = load_font(18)
    draw.text((8, 8), f"{title}    {label_left} | {label_right}", fill=(255, 255, 255), font=font)
    canvas.save(dest, format="PNG")


def _pct(value: float) -> str:
    return f"{value * 100:.2f}%"
