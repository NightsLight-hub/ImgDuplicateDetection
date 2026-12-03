# ImgCopyDetector

在本机比较一组图片，找出被平移、旋转或局部放大的相同区域，并生成带红框的并排对照图。图片和特征不会上传。

当前算法有相似变换（`similarity-ransac-v1`）、镜像和非刚性形变。三种结果分行显示。完整计划见 [design.md](design.md)。

## 运行

需要 [UV](https://docs.astral.sh/uv/) 和 Python 3.12。UV 会按 `uv.lock` 安装依赖。

```bash
uv sync --frozen
uv run img-copy-detector
```

终端会打印 `http://127.0.0.1:<端口>/`。macOS 也可以双击 `scripts/start-macos.command`，Windows 运行 `scripts/start-windows.bat`。服务只监听本机。

把 `config.example.toml` 复制为 `config.toml` 可改端口、数据目录和批量上限。环境变量 `IMG_COPY_DATA_ROOT`、`IMG_COPY_HOST`、`IMG_COPY_PORT`、`IMG_COPY_OPEN_BROWSER` 优先于配置文件。

## 使用

1. 选择或拖入至少两张 JPG / PNG。
2. 开始检测。检测过程中不能再开一批。
3. 结果出现后可按文件名或最小重复比例筛选。比例筛选不会重新检测。
4. 点开卡片查看全图红框、局部对照，以及缩放或旋转明显时的配准预览。配准预览不是原图。
5. 下载单张对照图或全部 ZIP。

一批结束后可以重新选图。上一批文件留在数据目录里，首页只显示最近一批。关掉网页不会停止检测；退出程序会中断未完成的计算，已经写出的结果还在。再次启动时，未完成的批次会显示为「上次检测已中断」。

默认数据目录：

- macOS：`~/Library/Application Support/ImgCopyDetector`
- Windows：`%LOCALAPPDATA%\ImgCopyDetector`

## 限制

- 一次最多 200 张，单张不超过 30 MB、2500 万像素。
- 能处理局部放大、旋转、平移重叠、左右或上下镜像，以及平滑的局部拉伸。镜像和非刚性各占一行，不会混进相似变换。
- 重复面积按内点凸包计算，红框是这个凸包的外接矩形。
- 默认只展示两侧比例较小值不低于 1% 的命中。更小的区域可以调低展示阈值查看。
- 绿色通道在高级参数里，默认使用灰度。
- Windows 启动脚本已提供，但这次没有在 Windows 上跑过安装和检测。

## 测试

```bash
uv run pytest --cov=img_copy_detector --cov-report=term-missing
```
