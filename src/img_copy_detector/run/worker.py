"""One background thread for the current batch."""

from __future__ import annotations

import logging
from pathlib import Path

import cv2

from img_copy_detector.detect.classify import transform_label
from img_copy_detector.detect.deform import match_nonrigid
from img_copy_detector.detect.features import cache_key, extract
from img_copy_detector.detect.match import match_features, match_mirror
from img_copy_detector.detect.preprocess import detection_view, load_rgb
from img_copy_detector.export.report import write_csv, write_zip
from img_copy_detector.ingest.validate import ImageRecord
from img_copy_detector.render.overview import render_pair
from img_copy_detector.run.store import atomic_write_json

logger = logging.getLogger("img_copy_detector")

PHASE_LABELS = {
    "import": "导入",
    "features": "提取特征",
    "pairs": "逐对检测",
    "export": "整理导出",
}


def phase_label(phase: str) -> str:
    return PHASE_LABELS.get(phase, phase)


def execute(run, cache_dir: Path) -> None:
    try:
        _extract_features(run, cache_dir)
        _compare(run)
        _export(run)
        run.finish("completed", "")
    except Exception:
        logger.exception("检测线程失败 run=%s", run.run_id)
        run.finish("failed", "检测中断，结果未完整导出")


def _extract_features(run, cache_dir: Path) -> None:
    run.set_progress(phase="features", feature_done=0)
    channel = run.params["channel"]
    edge = int(run.params["max_detect_edge"])
    for index, record in enumerate(run.images, start=1):
        rgb = load_rgb(record.original_path)
        gray, scale_x, scale_y = detection_view(rgb, channel, edge)
        record.scale_x = scale_x
        record.scale_y = scale_y
        key = cache_key(record.pixel_hash, channel, gray.shape[1], gray.shape[0])
        points, desc = extract(gray, cache_dir, key)
        record.keypoints = points
        record.descriptors = desc
        record.flip_h = _flipped_features(gray, "horizontal", cache_dir, record.pixel_hash, channel)
        record.flip_v = _flipped_features(gray, "vertical", cache_dir, record.pixel_hash, channel)
        run.set_progress(feature_done=index)


def _compare(run) -> None:
    run.set_progress(phase="pairs", pair_done=0)
    images: list[ImageRecord] = run.images
    total = len(images)
    done = 0
    for left in range(total):
        for right in range(left + 1, total):
            image_a = images[left]
            image_b = images[right]
            try:
                for offset, hit in enumerate(_hits_for(image_a, image_b, run.params, done)):
                    _store_hit(run, image_a, image_b, hit, done * 4 + offset)
            except Exception:
                logger.exception("图片对失败 %s %s", image_a.image_id, image_b.image_id)
                run.add_failure(image_a.filename, image_b.filename, "检测失败")
            done += 1
            run.set_progress(pair_done=done)


def _hits_for(image_a: ImageRecord, image_b: ImageRecord, params: dict, seed: int) -> list[dict]:
    if image_a.content_hash == image_b.content_hash or image_a.pixel_hash == image_b.pixel_hash:
        return [_identity(image_a, image_b)]
    if image_a.keypoints is None or image_b.keypoints is None:
        return []
    geometry = dict(
        size_a=(image_a.width, image_a.height),
        size_b=(image_b.width, image_b.height),
        scale_a=(image_a.scale_x, image_a.scale_y),
        scale_b=(image_b.scale_x, image_b.scale_y),
        params=params,
    )
    hits: list[dict] = []
    similar = match_features(
        image_a.keypoints,
        image_a.descriptors,
        image_b.keypoints,
        image_b.descriptors,
        seed=seed + 1,
        **geometry,
    )
    if similar is not None:
        similar["mirror"] = "none"
        hits.append(similar)
    mirrored = match_mirror(
        image_a.keypoints,
        image_a.descriptors,
        [("horizontal", *image_b.flip_h), ("vertical", *image_b.flip_v)],
        seed=seed + 17,
        **geometry,
    )
    hits.append(mirrored if mirrored is not None else _blank("mirror"))
    bent = match_nonrigid(
        image_a.keypoints,
        image_a.descriptors,
        image_b.keypoints,
        image_b.descriptors,
        **geometry,
    )
    if bent is not None:
        hits.append(bent)
    for mode, points, descriptors in (
        ("horizontal", *image_b.flip_h),
        ("vertical", *image_b.flip_v),
    ):
        bent_mirror = match_nonrigid(
            image_a.keypoints,
            image_a.descriptors,
            points,
            descriptors,
            mirror=mode,
            **geometry,
        )
        if bent_mirror is not None:
            hits.append(bent_mirror)
            break
    return hits


def _flipped_features(gray, mode: str, cache_dir: Path, pixel_hash: str, channel: str):
    code = 1 if mode == "horizontal" else 0
    flipped = cv2.flip(gray, code)
    key = cache_key(pixel_hash, channel, flipped.shape[1], flipped.shape[0], branch=mode)
    return extract(flipped, cache_dir, key)


def _blank(kind: str) -> dict:
    return {
        "transform": kind,
        "found": False,
        "tier": "none",
        "matrix": [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]],
        "scale": 1.0,
        "angle": 0.0,
        "ratio_a": 0.0,
        "ratio_b": 0.0,
        "score_ratio": 0.0,
        "bbox_a": [0, 0, 0, 0],
        "bbox_b": [0, 0, 0, 0],
        "polygon_a": [],
        "polygon_b": [],
        "inliers": 0,
        "inlier_ratio": 0.0,
        "reproj_median_px": 0.0,
        "mirror": "none",
    }


def _identity(image_a: ImageRecord, image_b: ImageRecord) -> dict:
    box_a = [0, 0, image_a.width, image_a.height]
    box_b = [0, 0, image_b.width, image_b.height]
    return {
        "transform": "identity",
        "tier": "high",
        "matrix": [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]],
        "scale": 1.0,
        "angle": 0.0,
        "ratio_a": 1.0,
        "ratio_b": 1.0,
        "score_ratio": 1.0,
        "bbox_a": box_a,
        "bbox_b": box_b,
        "polygon_a": [[0, 0], [image_a.width, 0], [image_a.width, image_a.height], [0, image_a.height]],
        "polygon_b": [[0, 0], [image_b.width, 0], [image_b.width, image_b.height], [0, image_b.height]],
        "inliers": 0,
        "inlier_ratio": 1.0,
        "reproj_median_px": 0.0,
        "mirror": "none",
    }


def _store_hit(run, image_a: ImageRecord, image_b: ImageRecord, hit: dict, index: int) -> None:
    result_id = f"res_{index + 1:04d}"
    found = hit.get("found", True)
    files: dict[str, str] = {}
    if found:
        overview = run.output_dir / "exports" / "overview" / f"{result_id}.png"
        crop = run.output_dir / "exports" / "crops" / f"{result_id}.png"
        aligned = run.output_dir / "exports" / "aligned" / f"{result_id}.png"
        rendered = render_pair(
            image_a.original_path,
            image_b.original_path,
            hit,
            filename_a=image_a.filename,
            filename_b=image_b.filename,
            overview_path=overview,
            crop_path=crop,
            aligned_path=aligned,
        )
        files = {
            "overview": f"overview_{result_id}",
            "crop": f"crop_{result_id}",
        }
        run.register_file(files["overview"], overview)
        run.register_file(files["crop"], crop)
        if rendered["aligned"] and aligned.is_file():
            aligned_id = f"aligned_{result_id}"
            run.register_file(aligned_id, aligned)
            files["aligned"] = aligned_id
    if found:
        label = transform_label(
            hit["transform"],
            float(hit["scale"]),
            float(hit["angle"]),
            hit.get("mirror") or "none",
        )
    else:
        label = "未发现镜像" if hit["transform"] == "mirror" else "未发现"
    algorithm, algorithm_label = _algorithm_for(hit["transform"])
    record = {
        "result_id": result_id,
        "run_id": run.run_id,
        "image_a": image_a.image_id,
        "image_b": image_b.image_id,
        "filename_a": image_a.filename,
        "filename_b": image_b.filename,
        "tier": hit["tier"],
        "found": found,
        "transform": hit["transform"],
        "transform_label": label,
        "algorithm": algorithm,
        "algorithm_label": algorithm_label,
        "ratio_a": hit["ratio_a"],
        "ratio_b": hit["ratio_b"],
        "score_ratio": hit["score_ratio"],
        "bbox_a": hit["bbox_a"],
        "bbox_b": hit["bbox_b"],
        "polygon_a": hit["polygon_a"],
        "polygon_b": hit["polygon_b"],
        "mapping": {
            "kind": hit["transform"],
            "direction": "a_to_b",
            "matrix": hit["matrix"],
            "mirror": hit.get("mirror") or "none",
            "method": algorithm,
        },
        "metrics": {
            "inliers": hit["inliers"],
            "inlier_ratio": hit["inlier_ratio"],
            "reproj_median_px": hit["reproj_median_px"],
            "scale": hit["scale"],
            "angle": hit["angle"],
        },
        "scale": hit["scale"],
        "angle": hit["angle"],
        "inliers": hit["inliers"],
        "files": files,
        "overview": files.get("overview"),
        "crop": files.get("crop"),
    }
    run.add_result(record)


def _algorithm_for(kind: str) -> tuple[str, str]:
    return {
        "identity": ("identity", "完全相同"),
        "similarity": ("similarity-ransac-v1", "相似变换"),
        "mirror": ("mirror", "镜像"),
        "nonrigid": ("nonrigid", "非刚性形变"),
        "mirror_nonrigid": ("mirror_nonrigid", "镜像加非刚性"),
    }.get(kind, ("similarity-ransac-v1", "相似变换"))


def _export(run) -> None:
    run.set_progress(phase="export")
    csv_path = run.output_dir / "results.csv"
    write_csv(csv_path, run.results)
    manifest = run.build_manifest()
    atomic_write_json(run.output_dir / "manifest.json", manifest)
    atomic_write_json(run.output_dir / "results.json", run.results_payload())
    zip_path = run.output_dir / "exports" / "bundle.zip"
    names = [
        ("results.csv", csv_path),
        ("results.json", run.output_dir / "results.json"),
        ("manifest.json", run.output_dir / "manifest.json"),
    ]
    for file_id, relative in manifest["files"].items():
        source = run.output_dir / relative
        if file_id.startswith("overview_"):
            names.append((f"overview/{source.name}", source))
        elif file_id.startswith("crop_"):
            names.append((f"crops/{source.name}", source))
        elif file_id.startswith("aligned_"):
            names.append((f"aligned/{source.name}", source))
    write_zip(zip_path, run.output_dir, names)
    run.register_file("bundle", zip_path)
    run.zip_ready = True
    run.touch()

