"""Runtime settings. Environment variables override config.toml."""

from __future__ import annotations

import os
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path


def default_data_root() -> Path:
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA")
        root = Path(base) if base else Path.home() / "AppData" / "Local"
    else:
        root = Path.home() / "Library" / "Application Support"
    return root / "ImgCopyDetector"


@dataclass
class Settings:
    host: str = "127.0.0.1"
    port: int = 0
    open_browser: bool = True
    data_root: Path = field(default_factory=default_data_root)
    max_files: int = 200
    max_file_bytes: int = 30 * 1024 * 1024
    max_pixels: int = 25_000_000
    max_detect_edge: int = 2400
    channel: str = "gray"
    nn_ratio: float = 0.75
    min_inliers: int = 10
    ransac_reproj_px: float = 5.0
    min_display_ratio: float = 0.01
    high_inliers: int = 30
    high_reproj_px: float = 3.0

    def detect_params(self, channel: str | None = None, min_display_ratio: float | None = None) -> dict:
        return {
            "channel": channel or self.channel,
            "nn_ratio": self.nn_ratio,
            "min_inliers": self.min_inliers,
            "ransac_reproj_px": self.ransac_reproj_px,
            "min_display_ratio": self.min_display_ratio if min_display_ratio is None else min_display_ratio,
            "max_detect_edge": self.max_detect_edge,
            "high_inliers": self.high_inliers,
            "high_reproj_px": self.high_reproj_px,
            "algorithm": "similarity-ransac-v1",
        }


def load_settings() -> Settings:
    settings = Settings()
    config_path = os.environ.get("IMG_COPY_CONFIG", "")
    path = Path(config_path) if config_path else Path("config.toml")
    if path.is_file():
        with path.open("rb") as handle:
            raw = tomllib.load(handle)
        _apply_file(settings, raw)
    if root := os.environ.get("IMG_COPY_DATA_ROOT"):
        settings.data_root = Path(root)
    if host := os.environ.get("IMG_COPY_HOST"):
        settings.host = host
    if port := os.environ.get("IMG_COPY_PORT"):
        settings.port = int(port)
    if flag := os.environ.get("IMG_COPY_OPEN_BROWSER"):
        settings.open_browser = flag not in {"0", "false", "False"}
    settings.data_root = Path(settings.data_root)
    return settings


def _apply_file(settings: Settings, raw: dict) -> None:
    if "host" in raw:
        settings.host = str(raw["host"])
    if "port" in raw:
        settings.port = int(raw["port"])
    if "open_browser" in raw:
        settings.open_browser = bool(raw["open_browser"])
    if raw.get("data_root"):
        settings.data_root = Path(str(raw["data_root"]))
    limits = raw.get("limits") or {}
    detect = raw.get("detect") or {}
    if "max_files" in limits:
        settings.max_files = int(limits["max_files"])
    if "max_file_bytes" in limits:
        settings.max_file_bytes = int(limits["max_file_bytes"])
    if "max_pixels" in limits:
        settings.max_pixels = int(limits["max_pixels"])
    if "max_detect_edge" in limits:
        settings.max_detect_edge = int(limits["max_detect_edge"])
    if "channel" in detect:
        settings.channel = str(detect["channel"])
    if "min_display_ratio" in detect:
        settings.min_display_ratio = float(detect["min_display_ratio"])
