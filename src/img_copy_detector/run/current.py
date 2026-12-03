"""The one visible batch, plus the lock that keeps it that way."""

from __future__ import annotations

import logging
import shutil
import threading
from pathlib import Path

import cv2
import numpy as np

from img_copy_detector import __version__
from img_copy_detector.config import Settings
from img_copy_detector.ingest.files import ingest_uploads
from img_copy_detector.run.store import atomic_write_json, new_run_id, now_iso, read_json
from img_copy_detector.run.worker import execute, phase_label

logger = logging.getLogger("img_copy_detector")


class BadRequest(Exception):
    def __init__(
        self,
        message: str,
        rejected: list[dict] | None = None,
        status_code: int = 400,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.rejected = rejected or []
        self.status_code = status_code


class Conflict(Exception):
    def __init__(self, run_id: str) -> None:
        super().__init__(run_id)
        self.run_id = run_id


class NotReady(Exception):
    pass


class Run:
    def __init__(
        self,
        run_id: str,
        output_dir: Path,
        params: dict,
        images: list,
        rejected: list[dict],
    ) -> None:
        self.run_id = run_id
        self.output_dir = Path(output_dir)
        self.params = params
        self.images = images
        self.rejected = rejected
        self.image_count = len(images)
        self.status = "running"
        self.phase = "import"
        self.pair_total = len(images) * (len(images) - 1) // 2
        self.pair_done = 0
        self.feature_done = 0
        self.hit_count = 0
        self.failed_count = 0
        self.failures: list[dict] = []
        self.results: list[dict] = []
        self.error_summary = ""
        self.started_at = now_iso()
        self.finished_at: str | None = None
        self.zip_ready = False
        self.files: dict[str, str] = {}
        self._lock = threading.Lock()
        for image in images:
            relative = image.thumb_path.resolve().relative_to(self.output_dir.resolve()).as_posix()
            self.files[f"thumb_{image.image_id}"] = relative

    @classmethod
    def load(cls, output_dir: Path) -> Run:
        state = read_json(output_dir / "state.json")
        manifest = read_json(output_dir / "manifest.json") if (output_dir / "manifest.json").is_file() else {}
        payload = read_json(output_dir / "results.json") if (output_dir / "results.json").is_file() else {}
        run = cls(
            run_id=state["run_id"],
            output_dir=output_dir,
            params=state.get("params") or {},
            images=[],
            rejected=state.get("rejected") or [],
        )
        run.status = state.get("status") or "interrupted"
        run.phase = state.get("phase") or "pairs"
        run.image_count = int(state.get("image_count") or 0)
        run.pair_total = int(state.get("pair_total") or 0)
        run.pair_done = int(state.get("pair_done") or 0)
        run.feature_done = int(state.get("feature_done") or 0)
        run.hit_count = int(state.get("hit_count") or 0)
        run.failed_count = int(state.get("failed_count") or 0)
        run.error_summary = state.get("error_summary") or ""
        run.started_at = state.get("started_at") or ""
        run.finished_at = state.get("finished_at")
        run.zip_ready = bool(state.get("zip_ready"))
        run.results = list(payload.get("results") or [])
        run.failures = list(payload.get("failed") or [])
        run.files = dict(manifest.get("files") or {})
        run.rejected = list(manifest.get("rejected") or run.rejected)
        return run

    def state_dict(self) -> dict:
        return {
            "run_id": self.run_id,
            "status": self.status,
            "phase": self.phase,
            "params": self.params,
            "image_count": self.image_count,
            "rejected": self.rejected,
            "pair_total": self.pair_total,
            "pair_done": self.pair_done,
            "feature_done": self.feature_done,
            "hit_count": self.hit_count,
            "failed_count": self.failed_count,
            "error_summary": self.error_summary,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "zip_ready": self.zip_ready,
        }

    def public(self) -> dict:
        with self._lock:
            return {
                "run_id": self.run_id,
                "status": self.status,
                "phase": self.phase,
                "phase_label": phase_label(self.phase),
                "image_count": self.image_count,
                "rejected": list(self.rejected),
                "pair_done": self.pair_done,
                "feature_done": self.feature_done,
                "pair_total": self.pair_total,
                "hit_count": self.hit_count,
                "undetermined_count": 0,
                "failed_count": self.failed_count,
                "pending_count": max(0, self.pair_total - self.pair_done),
                "error_summary": self.error_summary,
                "zip_ready": self.zip_ready,
                "started_at": self.started_at,
                "finished_at": self.finished_at,
            }

    def set_progress(self, **fields: object) -> None:
        with self._lock:
            for key, value in fields.items():
                setattr(self, key, value)
        self.touch()

    def touch(self) -> None:
        atomic_write_json(self.output_dir / "state.json", self.state_dict())

    def add_failure(self, filename_a: str, filename_b: str, reason: str) -> None:
        with self._lock:
            self.failed_count += 1
            self.failures.append({"pair": [filename_a, filename_b], "reason": reason})
        self.persist_results()

    def add_result(self, record: dict) -> None:
        with self._lock:
            self.results.append(record)
            self.hit_count = sum(1 for item in self.results if item.get("found", True))
        self.persist_results()

    def register_file(self, file_id: str, path: Path) -> None:
        relative = path.resolve().relative_to(self.output_dir.resolve()).as_posix()
        with self._lock:
            self.files[file_id] = relative
        self.persist_manifest()

    def finish(self, status: str, error: str) -> None:
        with self._lock:
            self.status = status
            self.error_summary = error
            self.finished_at = now_iso()
        self.persist_manifest()
        self.persist_results()
        self.touch()

    def results_payload(self) -> dict:
        with self._lock:
            return {
                "run_id": self.run_id,
                "algorithm": self.params.get("algorithm", "similarity-ransac-v1"),
                "params": self.params,
                "results": list(self.results),
                "failed": list(self.failures),
            }

    def persist_results(self) -> None:
        atomic_write_json(self.output_dir / "results.json", self.results_payload())

    def build_manifest(self) -> dict:
        with self._lock:
            images = [image.to_manifest() for image in self.images] if self.images else []
            return {
                "run_id": self.run_id,
                "version": __version__,
                "algorithm": self.params.get("algorithm", "similarity-ransac-v1"),
                "opencv": cv2.__version__,
                "numpy": np.__version__,
                "params": self.params,
                "images": images,
                "rejected": list(self.rejected),
                "files": dict(self.files),
            }

    def persist_manifest(self) -> None:
        atomic_write_json(self.output_dir / "manifest.json", self.build_manifest())

    def filtered_results(
        self,
        *,
        query: str,
        min_ratio: float | None,
        tier: str,
        offset: int,
        limit: int,
    ) -> dict:
        with self._lock:
            items = list(self.results)
            failures = list(self.failures)
            default_ratio = float(self.params.get("min_display_ratio", 0.01))
        threshold = default_ratio if min_ratio is None else min_ratio
        if query:
            needle = query.lower()
            items = [
                item
                for item in items
                if needle in item["filename_a"].lower() or needle in item["filename_b"].lower()
            ]
        items = [
            item
            for item in items
            if item.get("found") is False or float(item["score_ratio"]) >= threshold
        ]
        if tier in {"high", "review"}:
            items = [item for item in items if item["tier"] == tier]
        total = len(items)
        page = items[offset : offset + limit]
        return {
            "run_id": self.run_id,
            "total": total,
            "offset": offset,
            "limit": limit,
            "anomalies": {"undetermined": [], "failed": failures},
            "items": [_view(self.run_id, item) for item in page],
        }

    def resolve(self, file_id: str) -> Path | None:
        if file_id == "bundle" and not self.zip_ready:
            raise NotReady()
        with self._lock:
            relative = self.files.get(file_id)
        if not relative or relative.startswith("/") or ".." in Path(relative).parts:
            return None
        root = self.output_dir.resolve()
        path = (root / relative).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            return None
        return path


def _algorithm_label(item: dict) -> str:
    method = item.get("algorithm") or (item.get("mapping") or {}).get("method") or item.get("transform")
    return {
        "identity": "完全相同",
        "similarity-ransac-v1": "相似变换",
        "similarity": "相似变换",
        "mirror": "镜像",
        "nonrigid": "非刚性形变",
        "mirror_nonrigid": "镜像加非刚性",
    }.get(method, "相似变换")


def _view(run_id: str, item: dict) -> dict:
    files = item.get("files") or {}
    metrics = item.get("metrics") or {}
    return {
        "result_id": item["result_id"],
        "filename_a": item["filename_a"],
        "filename_b": item["filename_b"],
        "tier": item["tier"],
        "found": item.get("found", True),
        "tier_label": {"high": "高一致性", "review": "待核对", "none": "未发现"}.get(item["tier"], "待核对"),
        "transform": item["transform"],
        "transform_label": item.get("transform_label") or item["transform"],
        "mirror": (item.get("mapping") or {}).get("mirror") or "none",
        "algorithm": item.get("algorithm") or (item.get("mapping") or {}).get("method") or item["transform"],
        "algorithm_label": item.get("algorithm_label") or _algorithm_label(item),
        "ratio_a": item["ratio_a"],
        "ratio_b": item["ratio_b"],
        "score_ratio": item["score_ratio"],
        "thumb_a": f"/download/{run_id}/thumb_{item['image_a']}",
        "thumb_b": f"/download/{run_id}/thumb_{item['image_b']}",
        "overview": f"/download/{run_id}/{files['overview']}" if files.get("overview") else None,
        "crop": f"/download/{run_id}/{files['crop']}" if files.get("crop") else None,
        "aligned": (
            f"/download/{run_id}/{files['aligned']}" if files.get("aligned") else None
        ),
        "metrics": {
            "inliers": metrics.get("inliers", 0),
            "inlier_ratio": metrics.get("inlier_ratio", 0),
            "reproj_median_px": metrics.get("reproj_median_px", 0),
            "scale": metrics.get("scale", 1),
            "angle": metrics.get("angle", 0),
        },
    }


class RunManager:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._create = threading.Lock()
        self._state = threading.Lock()
        self.run: Run | None = None
        self._tokens: dict[str, str] = {}
        self.thread: threading.Thread | None = None
        _configure_logging(settings.data_root)
        self.recover()

    def recover(self) -> None:
        root = self.settings.data_root / "runs"
        if not root.is_dir():
            return
        states = sorted(root.glob("*/state.json"), key=lambda path: path.stat().st_mtime)
        if not states:
            return
        run = Run.load(states[-1].parent)
        if run.status == "running":
            run.status = "interrupted"
            run.error_summary = "上次检测已中断"
            run.finished_at = now_iso()
            run.touch()
        with self._state:
            self.run = run

    def snapshot(self) -> dict | None:
        with self._state:
            run = self.run
        if run is None:
            return None
        return run.public()

    def start(self, uploads: list[tuple[str, bytes]], request_token: str, params: dict) -> Run:
        if not request_token or len(request_token) > 80:
            raise BadRequest("请求令牌无效")
        with self._create:
            with self._state:
                if self.run is not None and self.run.status == "running":
                    raise Conflict(self.run.run_id)
                existing = self._tokens.get(request_token)
                if existing:
                    raise Conflict(existing)
            if len(uploads) > self.settings.max_files:
                raise BadRequest(f"一次最多 {self.settings.max_files} 张图片")
            total_bytes = sum(len(payload) for _, payload in uploads)
            if any(len(payload) > self.settings.max_file_bytes for _, payload in uploads):
                raise BadRequest("超过大小限制", status_code=413)
            if total_bytes > self.settings.max_files * self.settings.max_file_bytes:
                raise BadRequest("超过大小限制", status_code=413)
            staging = self.settings.data_root / "staging" / new_run_id()
            try:
                images, rejected = ingest_uploads(
                    uploads,
                    staging,
                    max_file_bytes=self.settings.max_file_bytes,
                    max_pixels=self.settings.max_pixels,
                )
                if len(images) < 2:
                    raise BadRequest("至少需要两张有效图片", rejected)
                run_id = new_run_id()
                output = self.settings.data_root / "runs" / run_id
                output.parent.mkdir(parents=True, exist_ok=True)
                staging.rename(output)
                for image in images:
                    image.relocate(staging, output)
                params = dict(params)
                params["image_count"] = len(images)
                run = Run(run_id, output, params, images, rejected)
                run.phase = "features"
                run.touch()
                run.persist_manifest()
                run.persist_results()
                with self._state:
                    if self.run is not None and self.run.status == "running":
                        raise Conflict(self.run.run_id)
                    self.run = run
                    self._tokens[request_token] = run_id
                cache = self.settings.data_root / "feature-cache"
                self.thread = threading.Thread(
                    target=execute,
                    args=(run, cache),
                    name=f"detect-{run_id}",
                    daemon=True,
                )
                self.thread.start()
                return run
            except Exception:
                if staging.exists():
                    shutil.rmtree(staging, ignore_errors=True)
                raise

    def results(
        self,
        run_id: str,
        *,
        query: str,
        min_ratio: float | None,
        tier: str,
        offset: int,
        limit: int,
    ) -> dict | None:
        run = self._visible(run_id)
        if run is None:
            return None
        return run.filtered_results(
            query=query,
            min_ratio=min_ratio,
            tier=tier,
            offset=offset,
            limit=limit,
        )

    def resolve(self, run_id: str, file_id: str) -> Path | None:
        run = self._visible(run_id)
        if run is None:
            return None
        return run.resolve(file_id)

    def _visible(self, run_id: str) -> Run | None:
        with self._state:
            run = self.run
        if run is None or run.run_id != run_id:
            return None
        return run


def _configure_logging(data_root: Path) -> None:
    log_dir = data_root / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    target = log_dir / "app.log"
    logger.setLevel(logging.INFO)
    for handler in logger.handlers:
        if isinstance(handler, logging.FileHandler) and Path(handler.baseFilename) == target:
            return
    handler = logging.FileHandler(target, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logger.addHandler(handler)
