"""Locate bundled files in a source checkout and in a frozen Windows build."""

from __future__ import annotations

import sys
from pathlib import Path


def bundle_root() -> Path:
    """Repository root, or the PyInstaller extraction directory."""
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS"))
    return Path(__file__).resolve().parents[2]


def static_dir() -> Path:
    if getattr(sys, "frozen", False):
        return bundle_root() / "img_copy_detector" / "static"
    return Path(__file__).resolve().parent / "static"


def font_file() -> Path:
    return bundle_root() / "assets" / "fonts" / "SourceHanSansCN-Regular.otf"
