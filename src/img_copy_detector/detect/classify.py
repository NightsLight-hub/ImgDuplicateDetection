"""Labels for the simple similarity matcher."""

from __future__ import annotations

import math


def tier_for(inliers: int, reproj_median: float, params: dict) -> str:
    if inliers >= int(params["high_inliers"]) and reproj_median <= float(params["high_reproj_px"]):
        return "high"
    return "review"


def tier_label(tier: str) -> str:
    return "高一致性" if tier == "high" else "待核对"


def similarity_parts(matrix: list[list[float]]) -> tuple[float, float]:
    linear_x = float(matrix[0][0])
    linear_y = float(matrix[1][0])
    scale = math.hypot(linear_x, linear_y)
    angle = math.degrees(math.atan2(linear_y, linear_x))
    return scale, angle


def transform_label(kind: str, scale: float, angle: float, mirror: str = "none") -> str:
    if kind == "identity":
        return "完全相同"
    if kind == "nonrigid":
        return "非刚性形变"
    if kind in {"mirror", "mirror_nonrigid"}:
        name = "水平镜像" if mirror == "horizontal" else "垂直镜像"
        if kind == "mirror_nonrigid":
            return f"{name} · 非刚性"
        parts = [name]
        if scale >= 1.08:
            parts.append(f"图二放大 {scale:.2f}×")
        elif scale <= 0.92:
            parts.append(f"图二缩小 {scale:.2f}×")
        if abs(angle) >= 3:
            parts.append(f"旋转 {angle:.0f}°")
        return " · ".join(parts)
    parts = ["相似"]
    if scale >= 1.08:
        parts.append(f"图二放大 {scale:.2f}×")
    elif scale <= 0.92:
        parts.append(f"图二缩小 {scale:.2f}×")
    if abs(angle) >= 3:
        parts.append(f"旋转 {angle:.0f}°")
    return " · ".join(parts)
