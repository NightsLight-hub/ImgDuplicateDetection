"""Prefer the bundled Source Han Sans, then a platform Chinese font."""

from __future__ import annotations

import sys
from functools import lru_cache
from pathlib import Path

from PIL import ImageFont

_BUNDLED = "SourceHanSansCN-Regular.otf"


def _candidates() -> list[Path]:
    here = Path(__file__).resolve()
    repo = here.parents[3]
    paths = [
        repo / "assets" / "fonts" / _BUNDLED,
        Path.cwd() / "assets" / "fonts" / _BUNDLED,
    ]
    if sys.platform == "win32":
        windir = Path("C:/Windows/Fonts")
        paths.extend([windir / "msyh.ttc", windir / "simhei.ttf", windir / "simsun.ttc"])
    else:
        paths.extend(
            [
                Path("/System/Library/Fonts/PingFang.ttc"),
                Path("/System/Library/Fonts/STHeiti Light.ttc"),
                Path("/Library/Fonts/Arial Unicode.ttf"),
            ]
        )
    return paths


@lru_cache(maxsize=8)
def load_font(size: int) -> ImageFont.ImageFont:
    for path in _candidates():
        if path.is_file():
            try:
                return ImageFont.truetype(str(path), size=size)
            except OSError:
                continue
    return ImageFont.load_default()
