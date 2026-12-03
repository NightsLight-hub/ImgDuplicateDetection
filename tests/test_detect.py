import cv2
import numpy as np
from pathlib import Path
from PIL import Image

from img_copy_detector.config import Settings
from img_copy_detector.detect.deform import match_nonrigid
from img_copy_detector.detect.features import extract
from img_copy_detector.detect.match import match_features, match_mirror
from img_copy_detector.detect.preprocess import detection_view
from img_copy_detector.detect.region import region_from_points
from img_copy_detector.render.overview import render_pair
from img_copy_detector.ingest.files import ingest_uploads
from img_copy_detector.ingest.validate import decode_image
from tests.synthetic import box_iou, magnified_pair, png_bytes, textured


def test_hull_area_is_smaller_than_bounding_box() -> None:
    points = np.array([[0, 10], [10, 0], [20, 10], [10, 30]], dtype=np.float32)
    region = region_from_points(points, 40, 40)
    assert region is not None
    width = region["bbox"][2] - region["bbox"][0]
    height = region["bbox"][3] - region["bbox"][1]
    assert region["area"] < width * height


def test_narrow_images_keep_both_titles(tmp_path) -> None:
    left = tmp_path / "a.png"
    right = tmp_path / "b.png"
    Image.new("RGB", (32, 24), (10, 20, 30)).save(left)
    Image.new("RGB", (32, 24), (10, 20, 30)).save(right)
    dest = tmp_path / "overview.png"
    render_pair(
        left,
        right,
        {
            "transform": "identity",
            "scale": 1,
            "angle": 0,
            "ratio_a": 1,
            "ratio_b": 1,
            "bbox_a": [0, 0, 32, 24],
            "bbox_b": [0, 0, 32, 24],
            "polygon_a": [[0, 0], [32, 0], [32, 24], [0, 24]],
            "polygon_b": [[0, 0], [32, 0], [32, 24], [0, 24]],
        },
        filename_a="图一.png",
        filename_b="图二.png",
        overview_path=dest,
        crop_path=tmp_path / "crop.png",
        aligned_path=None,
    )
    with Image.open(dest) as image:
        assert image.width > 280


def test_local_magnification_is_found(tmp_path) -> None:
    base, other, box_a, box_b = magnified_pair()
    images, rejected = ingest_uploads(
        [("图一.png", png_bytes(base)), ("图二.png", png_bytes(other))],
        tmp_path,
        max_file_bytes=5_000_000,
        max_pixels=5_000_000,
    )
    assert rejected == []
    assert images[0].filename == "图一.png"
    params = Settings().detect_params()
    prepared = []
    for record in images:
        rgb = np.asarray(Image.open(record.original_path).convert("RGB"))
        gray, scale_x, scale_y = detection_view(rgb, "gray", params["max_detect_edge"])
        points, desc = extract(gray, tmp_path / "cache", record.pixel_hash)
        prepared.append((record, points, desc, scale_x, scale_y))
    hit = match_features(
        prepared[0][1],
        prepared[0][2],
        prepared[1][1],
        prepared[1][2],
        size_a=(images[0].width, images[0].height),
        size_b=(images[1].width, images[1].height),
        scale_a=(prepared[0][3], prepared[0][4]),
        scale_b=(prepared[1][3], prepared[1][4]),
        params=params,
        seed=1,
    )
    assert hit is not None
    assert hit["scale"] > 1.5
    assert box_iou(hit["bbox_a"], box_a) > 0.45
    assert box_iou(hit["bbox_b"], box_b) > 0.45
    bbox_area = (hit["bbox_a"][2] - hit["bbox_a"][0]) * (hit["bbox_a"][3] - hit["bbox_a"][1])
    assert hit["ratio_a"] * images[0].width * images[0].height < bbox_area
    bent = match_nonrigid(
        prepared[0][1],
        prepared[0][2],
        prepared[1][1],
        prepared[1][2],
        size_a=(images[0].width, images[0].height),
        size_b=(images[1].width, images[1].height),
        scale_a=(prepared[0][3], prepared[0][4]),
        scale_b=(prepared[1][3], prepared[1][4]),
        params=params,
    )
    assert bent is None or bent["transform"] == "nonrigid"


def test_unrelated_images_do_not_match(tmp_path) -> None:
    left = textured(480, 360, 3)
    right = textured(480, 360, 8)
    right[:, :] = np.clip(right.astype(np.int16) + 80, 0, 255).astype(np.uint8)
    images, _ = ingest_uploads(
        [("a.png", png_bytes(left)), ("b.png", png_bytes(right))],
        tmp_path,
        max_file_bytes=5_000_000,
        max_pixels=5_000_000,
    )
    params = Settings().detect_params()
    views = []
    for record in images:
        rgb = np.asarray(Image.open(record.original_path).convert("RGB"))
        gray, scale_x, scale_y = detection_view(rgb, "gray", 800)
        points, desc = extract(gray, tmp_path / "cache", record.image_id)
        views.append((points, desc, scale_x, scale_y, record))
    hit = match_features(
        views[0][0],
        views[0][1],
        views[1][0],
        views[1][1],
        size_a=(images[0].width, images[0].height),
        size_b=(images[1].width, images[1].height),
        scale_a=(views[0][2], views[0][3]),
        scale_b=(views[1][2], views[1][3]),
        params=params,
    )
    assert hit is None


def test_horizontal_mirror_is_drawn_on_the_original(tmp_path) -> None:
    base = textured(640, 480, 4)
    x0, y0, side = 70, 50, 220
    other = textured(640, 480, 12)
    ox, oy = 280, 150
    other[oy : oy + side, ox : ox + side] = cv2.flip(base[y0 : y0 + side, x0 : x0 + side], 1)
    params = Settings().detect_params()
    left = _features(base, tmp_path / "a")
    right = _features(other, tmp_path / "b")
    hit = match_mirror(
        left[0],
        left[1],
        [("horizontal", right[2], right[3]), ("vertical", right[4], right[5])],
        size_a=(base.shape[1], base.shape[0]),
        size_b=(other.shape[1], other.shape[0]),
        scale_a=(left[6], left[7]),
        scale_b=(right[6], right[7]),
        params=params,
        seed=2,
    )
    assert hit is not None
    assert hit["mirror"] == "horizontal"
    assert box_iou(hit["bbox_a"], [x0, y0, x0 + side, y0 + side]) > 0.45
    assert box_iou(hit["bbox_b"], [ox, oy, ox + side, oy + side]) > 0.45


def test_smooth_warp_uses_nonrigid(tmp_path) -> None:
    base = textured(480, 360, 6)
    height, width = base.shape[:2]
    yy, xx = np.indices((height, width), dtype=np.float32)
    warped = cv2.remap(
        base,
        xx + 18 * np.sin(yy / 28.0),
        yy + 12 * np.sin(xx / 36.0),
        cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_REFLECT,
    )
    params = Settings().detect_params()
    left = _features(base, tmp_path / "warp-a")
    right = _features(warped, tmp_path / "warp-b")
    hit = match_nonrigid(
        left[0],
        left[1],
        right[0],
        right[1],
        size_a=(width, height),
        size_b=(warped.shape[1], warped.shape[0]),
        scale_a=(left[6], left[7]),
        scale_b=(right[6], right[7]),
        params=params,
    )
    assert hit is not None
    assert hit["transform"] == "nonrigid"
    assert hit["reproj_median_px"] <= 8


def _features(image: np.ndarray, cache: Path):
    gray, scale_x, scale_y = detection_view(image, "gray", 2400)
    points, desc = extract(gray, cache, "original")
    horizontal, horizontal_desc = extract(cv2.flip(gray, 1), cache, "horizontal")
    vertical, vertical_desc = extract(cv2.flip(gray, 0), cache, "vertical")
    return points, desc, horizontal, horizontal_desc, vertical, vertical_desc, scale_x, scale_y


def test_exif_orientation_and_alpha() -> None:
    image = Image.new("RGB", (40, 16), (255, 0, 0))
    exif = Image.Exif()
    exif[274] = 6
    buffer = __import__("io").BytesIO()
    image.save(buffer, format="JPEG", exif=exif.tobytes())
    upright, meta = decode_image(buffer.getvalue(), 1_000_000)
    assert meta["orientation_applied"] is True
    assert upright.size == (16, 40)

    transparent = Image.new("RGBA", (8, 8), (255, 0, 0, 0))
    alpha_buffer = __import__("io").BytesIO()
    transparent.save(alpha_buffer, format="PNG")
    flat, alpha_meta = decode_image(alpha_buffer.getvalue(), 1_000_000)
    assert alpha_meta["alpha_composited"] is True
    assert flat.getpixel((0, 0)) == (0, 0, 0)
