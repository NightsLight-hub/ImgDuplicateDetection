"""Write CSV and a path-safe ZIP from files already on disk."""

from __future__ import annotations

import csv
import zipfile
from pathlib import Path


CSV_FIELDS = [
    "result_id",
    "filename_a",
    "filename_b",
    "tier",
    "transform",
    "transform_label",
    "ratio_a",
    "ratio_b",
    "score_ratio",
    "bbox_a",
    "bbox_b",
    "inliers",
    "scale",
    "angle",
    "overview",
    "crop",
]


def write_csv(path: Path, results: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_FIELDS, extrasaction="ignore")
        writer.writeheader()
        for item in results:
            row = dict(item)
            row["bbox_a"] = _join(item.get("bbox_a"))
            row["bbox_b"] = _join(item.get("bbox_b"))
            writer.writerow(row)


def write_zip(path: Path, run_dir: Path, names: list[tuple[str, Path]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".zip.tmp")
    root = run_dir.resolve()
    with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for arcname, source in names:
            safe = _safe_arcname(arcname)
            resolved = source.resolve()
            if not resolved.is_relative_to(root) or not resolved.is_file():
                continue
            archive.write(resolved, safe)
    temporary.replace(path)


def _safe_arcname(name: str) -> str:
    parts = [part for part in Path(name).parts if part not in {"", ".", ".."}]
    return "/".join(parts)


def _join(values) -> str:
    if not values:
        return ""
    return " ".join(str(v) for v in values)
