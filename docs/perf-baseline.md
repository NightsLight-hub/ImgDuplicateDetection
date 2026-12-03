# 性能记录

机器：Apple M2 Pro，16 GB，macOS arm64。时间：2026-12-02。算法：`similarity-ransac-v1`。

| 样本 | 尺寸 | 图片对 | 耗时 | 峰值内存 |
| --- | --- | --- | --- | --- |
| 合成局部放大 | 720×540 与 640×640 | 1 | 0.35 秒 | 约 272 MB |

峰值内存包含 Python、NumPy 和 OpenCV 进程，不是检测增量。Windows 尚未测量。
