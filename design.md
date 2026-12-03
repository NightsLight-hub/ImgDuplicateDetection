# 批量图片重复区域检测工具 — 详细开发计划

版本：0.1  
日期：2026-12-02  
依据：《批量图片重复区域检测工具需求说明与概要设计》0.2 草案  
包管理：UV 0.13.x  
实现语言：Python 3.12  

本文把需求文档中的建议默认值锁定为开发决策，并拆成可实施的模块、接口、算法阶段和验收门槛。形变幅度与最低召回率在阶段一用样本校准后再写入配置，不在本文假装已经验证。

## 0. 当前迭代（2026-12-02 调整）

比较能力分步做。这一迭代只回答一件事：两张图里有一块内容，其中一张把这块放大了，程序要能把这块找出来并画出红框。镜像、非刚性、多尺度块搜索都放到后续迭代。第 9.4 节本迭代不实现。SciPy 仍留在 `uv.lock` 里，业务代码先不调用。

这一迭代要做完的产品闭环，对应原阶段 2、3、4：

- 单首页：选图、开始、进度、结果、下载。
- 内置单任务、刷新恢复、重启后把未完成批次显示为已中断。
- 全图红框对照、局部对照；缩放或旋转明显时附加配准预览，并标明不是原图。
- `results.csv`、`results.json`、`manifest.json`、ZIP、下载白名单。
- macOS 上用合成样本自动测试。Windows 只提供启动脚本，未在 Windows 上跑通之前，不算双平台交付完成。

算法就用相似变换（平移、旋转、均匀缩放），OpenCV `estimateAffinePartial2D` + SIFT。区域用两侧内点的凸包，面积用凸包像素，红框用凸包的外接矩形。

本迭代参数（只为局部放大能检出，不沿用后文更严的网格门槛）：

| 项 | 值 |
| --- | --- |
| 最近邻比率 | 0.75。先做双向互检；互检后内点不足时，退回单向比率 |
| 最少内点 | 10 |
| 网格覆盖 | 不要求。局部小块会被 8×8 网格门槛挡掉 |
| 未命中 | 相似变换失败记为无重复，不记「无法判断」 |
| 高一致性 | 内点不少于 30，且检测图重投影中位数不超过 3 像素 |
| 其余命中 | 待核对 |
| 方法名 | `similarity-ransac-v1` |

算法门禁用合成图，不依赖荧光原图：从一张纹理图裁出一块，放大后贴到另一张不同背景上，两侧红框都要落在这块上。荧光样例和镜像、非刚性样本仍是后续门禁。

这一迭代的检测、首页、导出和 macOS 测试已经写进仓库，启动命令是 `uv run img-copy-detector`。Windows 仍只交付脚本，没有在 Windows 上跑过。

## 1. 目标与非目标

### 1.1 首版要交付的能力

- 本地单用户服务，浏览器单首页完成选图、检测、看进度、看结果、下载。
- 一组图片两两比对（只处理 `i < j`），找出局部重复区域，而不是只判断整图是否相同。
- 覆盖平移、裁切、旋转、缩放、适度亮度变化、水平/垂直镜像（可与旋转组合）、局部连续平滑的非刚性形变。
- 每个图片对先返回一个主要连续重复区域，并给出两侧各自的重复面积比例。
- 输出全图红框并排对照图、局部对照图，以及 `results.csv`、`results.json`、`manifest.json` 和 ZIP。
- 任意时刻只有一个检测任务；刷新首页能恢复当前或最近一批的已落盘结果。
- macOS 与 Windows 都要实际跑通安装、启动、检测、下载。

### 1.2 首版明确不做

- 任务队列、任务列表、历史管理页、取消按钮、退出后自动续算。
- 数据库、前端构建框架、CDN、远程 API、多进程调度。
- 单张图内部查重、多页 TIFF、16 位或专业显微格式、自动拼图、在线协作。
- 多个采用不同变换的独立拼接图块、严重模糊、大幅曝光变化。
- 双击安装包与代码签名。
- 任意形变都能检出的承诺。

### 1.3 已锁定的默认值

| 项 | 决策 |
| --- | --- |
| 格式 | JPG、JPEG、PNG；按内容解码，不只看扩展名 |
| 单文件 | 不超过 30 MB，且不超过 2500 万像素 |
| 批量 | 默认最多 200 张有效图片；超出拒绝并提示 |
| 图片对 | `N*(N-1)/2`，200 张为 19900 对 |
| 检测图 | 最长边不超过 2400 像素，坐标映射回 EXIF 校正后的原分辨率 |
| 展示筛选 | 两侧重复比例的较小值默认不低于 0.01；调低只改展示 |
| 输出 | PNG；红框为外接矩形；面积按掩膜或多边形 |
| 监听 | 仅 `127.0.0.1`，启动时选可用端口并打印地址 |
| 交付 | 源码、`uv.lock`、macOS/Windows 启动脚本、配置样例、使用说明 |

荧光样例验收必须使用绿色通道。界面默认通道仍是灰度，高级参数里提供绿色通道，避免普通照片被默认改通道。

## 2. 技术方案

```text
浏览器单页 (原生 HTML/CSS/JS，随程序提供)
        |  轮询 GET /api/home ，约 1 秒；空闲后放慢
        v
FastAPI 进程（页面、静态资源、API 同一进程）
        |  CurrentRun + 创建锁，拒绝并发
        v
单个后台线程
        |  预处理 -> 特征缓存 -> 逐对匹配 -> 区域 -> 绘图 -> 落盘
        v
任务目录：originals / thumbnails / features / results / exports
         state.json / results.json / manifest.json
```

- Web 线程只读内存中的 `CurrentRun` 和已原子替换的 JSON，不在请求路径里做检测。
- 进度、结果、掩膜引用随每对完成增量写入，刷新不丢已完成结果。
- 特征与大掩膜走二进制文件，JSON 只存引用。
- 非刚性方法在阶段一于「薄板样条」和「分片仿射」之间二选一，选定后把算法版本写入结果。

### 2.1 为什么用这些库

| 用途 | 选择 | 原因 |
| --- | --- | --- |
| HTTP | FastAPI + Uvicorn | 上传、JSON、静态页足够，无需数据库 |
| 图像与 SIFT | `opencv-python-headless` 5.1 | SIFT、RANSAC 相似变换、remap、绘图 |
| EXIF 与缩略图 | Pillow | `ImageOps.exif_transpose`，PNG/JPEG 解码校验 |
| 数组 | NumPy | 掩膜面积、坐标、网格 |
| 非刚性 | SciPy `RBFInterpolator` | 薄板样条核，无需再引入 scikit-image；若阶段一证明分片仿射更稳，则用 OpenCV `remap` 实现，SciPy 仍保留做插值 |
| 测试 | pytest + httpx | API 与算法分开测 |

不引入 SQLAlchemy、Redis、Celery、React、OpenCV 的 GUI 包（`opencv-python` 含 HighGUI，服务器不需要）。

## 3. UV 包管理

解释器固定为 Python 3.12，由 UV 自行安装，不依赖本机是否已有 Python。macOS（Apple Silicon 与 Intel）和 Windows x64 都使用同一 `uv.lock`。

### 3.1 初始化命令

下列命令已经在仓库根目录执行过。不要再次 `uv init`。新机器或 CI 只做同步：

```bash
uv sync --frozen
uv run img-copy-detector
uv run pytest
```

首次搭环境时用过的命令留作记录：

```bash
uv python pin 3.12
uv init --name img-copy-detector --package --python 3.12
uv add fastapi "uvicorn[standard]" python-multipart opencv-python-headless numpy pillow scipy
uv add --dev pytest pytest-cov httpx
uv lock
uv sync
```

日常命令：

```bash
uv run img-copy-detector          # 启动服务
uv run pytest                     # 全量测试
uv run pytest --cov=img_copy_detector --cov-report=term-missing
uv tree                           # 检查依赖树
```

升级依赖时只通过 `uv lock --upgrade-package <name>` 或 `uv add`，禁止手改 `uv.lock`。CI 与两台验收机器使用 `uv sync --frozen`，保证与锁文件一致。

### 3.2 `pyproject.toml` 约定

仓库已用 UV 0.13 初始化。构建后端保持 `uv_build`，不改成 hatchling。解释器约束为 `>=3.12,<3.13`。运行依赖与开发依赖的下界以当前 `uv.lock` 为准，下面是已锁定的主要版本，后续只用 `uv lock --upgrade-package` 升级：

| 包 | 已锁定版本 |
| --- | --- |
| Python | 3.12 |
| fastapi | 0.165.0 |
| uvicorn | 0.55.0 |
| python-multipart | 0.0.34 |
| opencv-python-headless | 5.1.0.95 |
| numpy | 2.5.5 |
| pillow | 13.0.0 |
| scipy | 1.18.1 |
| pytest | 9.2.0 |
| pytest-cov | 7.1.0 |
| httpx | 0.29.0 |

入口先放在包的 `__init__.py`：`img-copy-detector = "img_copy_detector:main"`。阶段 0.2 增加 `main.py` 后，把入口改为 `img_copy_detector.main:main`，避免启动逻辑堆在 `__init__` 里。

OpenCV 5.1 仍提供 `cv2.SIFT_create` 和 `cv2.estimateAffinePartial2D`（本机锁定包已核对）。阶段一若 Windows 轮子的导出符号不同，以该平台的 `uv sync --frozen` 结果为准，不降回 OpenCV 4，除非 5.1 在 Windows 上无法安装。

pytest 配置在阶段 0 补进 `pyproject.toml`：

```toml
[tool.pytest.ini_options]
testpaths = ["tests"]
addopts = "-q"
```

### 3.3 启动脚本

- `scripts/start-macos.command`：`cd` 到仓库根，执行 `uv sync --frozen`（若本机无 `.venv`）后 `uv run img-copy-detector`，并 `open` 打印出的 URL。
- `scripts/start-windows.bat`：同样顺序，使用 `start` 打开浏览器。
- 脚本不激活 conda、不调用系统 `pip`。

## 4. 仓库布局

```text
ImgCopyDetector/
  pyproject.toml
  uv.lock
  .python-version              # 3.12
  design.md
  README.md
  config.example.toml
  assets/fonts/                # 可再分发的中文字体，随仓库提供
  scripts/start-macos.command
  scripts/start-windows.bat
  src/img_copy_detector/
    __init__.py                # __version__，写入结果的算法版本
    main.py                    # 读配置、绑端口、打印 URL、可选打开浏览器
    config.py                  # 路径、上限、算法起点参数
    web/
      app.py                   # FastAPI 路由与静态挂载
      security.py              # Origin / 会话令牌、路径白名单
      schemas.py               # 请求与响应模型
    run/
      current.py               # CurrentRun、创建锁、request_token
      worker.py                # 唯一后台线程与阶段推进
      store.py                 # 原子 JSON、manifest、重启恢复
    ingest/
      validate.py              # 体积、像素、解码、EXIF、透明通道
      files.py                 # image_id、内容哈希、不覆盖同名文件
    detect/
      preprocess.py            # 方向、检测缩放、灰度/绿色通道、掩膜
      features.py              # SIFT、镜像分支、缓存键
      match.py                 # 比率、双向一致、相似变换 RANSAC
      deform.py                # 局部网格、薄板样条或分片仿射、折叠检查
      region.py                # 重叠视野与局部图块、面积、外接框
      classify.py              # 高一致性 / 待核对 / 无法判断 / 失败
    render/
      overview.py              # 左右全图红框与中文标注
      crops.py                 # 原朝向局部图；形变另附配准预览
      font.py
    export/
      report.py                # csv / json
      zipfile.py               # 安全路径 ZIP
    static/
      index.html
      app.js
      app.css
  tests/
    fixtures/                  # 小图与生成脚本，大样例不进 git
    test_ingest.py
    test_match_rigid.py
    test_match_mirror.py
    test_deform.py
    test_region.py
    test_api_single_run.py
    test_export.py
  data/                        # gitignore，验收样例与输出根目录
```

`data/` 和运行输出不提交。荧光原图放在 `data/samples/fluorescence/`，由验收说明指向本机路径。

## 5. 配置

`config.example.toml` 复制为用户可选的 `config.toml`，环境变量 `IMG_COPY_CONFIG` 可覆盖路径。缺省时使用代码内默认值。

```toml
host = "127.0.0.1"
port = 0                      # 0 表示由系统分配空闲端口
open_browser = true
data_root = ""                # 空则使用平台数据目录下的 ImgCopyDetector

[limits]
max_files = 200
max_file_bytes = 31457280     # 30 MiB
max_pixels = 25000000
max_detect_edge = 2400

[detect]
channel = "gray"              # gray | green
ncc_ratio = 0.70              # 最近邻比率起点
min_inliers = 20
min_inlier_ratio = 0.50
ransac_reproj_px = 4.0        # 检测图像素
min_display_ratio = 0.01
grid_cells = 8                # 每维网格数，内点需覆盖多格

[deform]
enabled = true
max_displacement_ratio = 0.15 # 相对检测图短边，阶段一可改
max_local_stretch = 1.35
min_region_ratio = 0.01
```

`max_displacement_ratio` 与 `max_local_stretch` 是阶段一的起点，不是已验收边界。验收通过后把最终值写回默认配置，并在 `README` 标明可检出范围。

数据根目录：

- macOS：`~/Library/Application Support/ImgCopyDetector`
- Windows：`%LOCALAPPDATA%\ImgCopyDetector`
- 测试：临时目录

每批目录：`{data_root}/runs/{run_id}/`。`run_id` 使用时间前缀加 8 位随机十六进制，例如 `20261202T155501-a1b2c3d4`。用户不需要看到或输入它，但所有读接口都带上，避免旧标签页读到下一批。

## 6. 数据模型

### 6.1 Image

导入成功后写入 `manifest.json` 的 `images[]`。

| 字段 | 含义 |
| --- | --- |
| `image_id` | `img_` + 内容哈希前 12 位 + 序号，保证同内容不同文件也不冲突 |
| `filename` | 原始文件名，仅展示 |
| `relative_path` | 相对本 run 的 `originals/{image_id}.png`，统一存成已应用 EXIF 的 PNG |
| `content_hash` | SHA-256 |
| `width` `height` | EXIF 校正后的像素尺寸 |
| `orientation_applied` | 是否做过 EXIF 旋转 |
| `alpha_composited` | 是否曾有透明通道；背景固定为黑色 `(0,0,0)` |
| `detect_scale_x` `detect_scale_y` | 检测图到原图的比例，`原图坐标 = 检测坐标 * scale` |
| `feature_keys` | 各分支缓存键列表 |
| `status` | `ok` 或 `rejected` |
| `error` | 拒绝原因，成功时为空 |

损坏文件也记入 manifest，不进入配对。

### 6.2 CurrentRun

只存在内存。重启后不恢复线程，只从磁盘恢复「已中断」展示。

| 字段 | 含义 |
| --- | --- |
| `run_id` | 本批标识 |
| `request_token` | 页面生成的一次性令牌，防止双击 |
| `status` | `idle` `running` `completed` `failed` `interrupted` |
| `phase` | `import` `features` `pairs` `export` |
| `params` | 开始时冻结的检测参数 |
| `image_count` | 有效图片数 |
| `pair_total` `pair_done` | 图片对进度 |
| `hit_count` | 已落盘且过默认筛选的命中数 |
| `undetermined_count` `failed_count` | 无法判断、失败 |
| `started_at` `finished_at` | ISO8601 本地时间 |
| `error_summary` | 首页一句话 |
| `output_dir` | 绝对路径，不返回给浏览器 |
| `zip_ready` | ZIP 是否已在后台写完 |

阶段只按这四个对外。非刚性验证算在 `pairs` 内部，不单独做进度阶段，避免用户以为又进入新任务。

计数闭合：正常结束时 `pair_done == pair_total`，且 `pair_total = hits_saved + undetermined + failed`（命中含高一致性和待核对）。中断时额外展示 `pair_total - pair_done` 为未处理。特征提取进行中时 `pair_done` 保持 0，页面文案用阶段名，不能显示成 100%。

### 6.3 单对结果

`results.json` 是数组，每完成一对追加并用原子替换写回整个文件。200 张规模的 JSON 以命中和异常为主；「确认无重复」不给每对一条大对象，只在 `state.json` 里累计计数。无法判断和失败要落盘，因为首页要展开摘要。

```json
{
  "result_id": "res_0017",
  "run_id": "20261202T155501-a1b2c3d4",
  "image_a": "img_ab12cd34ef56_0",
  "image_b": "img_7890abcd1234_1",
  "filename_a": "图一.png",
  "filename_b": "图二.png",
  "tier": "high",
  "transform": "similarity",
  "score_ratio": 0.3158,
  "ratio_a": 0.3158,
  "ratio_b": 0.3158,
  "bbox_a": [760, 0, 2448, 938],
  "bbox_b": [0, 1110, 1688, 2048],
  "polygon_a": "results/res_0017_poly_a.json",
  "polygon_b": "results/res_0017_poly_b.json",
  "mask_a": null,
  "mask_b": null,
  "mapping": {
    "kind": "similarity",
    "direction": "a_to_b",
    "matrix": [[1, 0, -760], [0, 1, 1110], [0, 0, 1]],
    "mirror": "none"
  },
  "metrics": {
    "inliers": 2091,
    "inlier_ratio": 0.62,
    "reproj_median_px": 1.4,
    "grid_cells_hit": 12,
    "texture_ncc": 0.994,
    "branch": "original"
  },
  "files": {
    "overview": "exports/overview/res_0017.png",
    "crop": "exports/crops/res_0017.png",
    "aligned_preview": null
  }
}
```

`tier`：`high`（高一致性）或 `review`（待核对）。`transform`：`identity` `similarity` `mirror` `nonrigid` `mirror_nonrigid`。

`bbox_*` 为原图坐标轴对齐外接矩形 `[x0, y0, x1, y1]`，左闭右开。面积用 `polygon_*` 或 `mask_*`，禁止用外接矩形面积填 `ratio_*`。

完全相同哈希走快速路径：`transform=identity`，两侧比例为 1，框为整图，`tier=high`。

非刚性时 `mapping.kind=deformation`，`matrix` 为空，增加：

```json
{
  "kind": "deformation",
  "direction": "a_to_b",
  "mirror": "horizontal",
  "control_points": "results/res_0017_controls.json",
  "method": "tps-v1"
}
```

镜像的坐标必须先反映射回未翻转的原图，再写入 `bbox` 和多边形。配准预览若存在，文件名带 `aligned`，图上写明「配准预览，非原图」以及镜像方向。

### 6.4 原子写入

写 `state.json`、`results.json`、`manifest.json` 时先写同目录临时文件，`flush` 并关闭句柄后再 `os.replace`。Windows 上替换前必须关闭源文件和目标的其他句柄。特征文件写完即不再改，缓存键对上就可复用。

## 7. HTTP 接口

只实现这五类。静态文件走 `GET /static/...`。除 `GET /` 与静态资源外，写操作校验 `Origin` 为本次启动的 `http://127.0.0.1:{port}`，或请求头 `X-Session-Token` 等于进程启动时生成的令牌。令牌写在首页 HTML 的 meta 中，不放到可被其他站点读的 Cookie 上（使用内存注入即可）。文件名和错误字符串进 HTML 前由前端用 `textContent` 赋值，服务端 CSV 也对公式前缀做转义。

### 7.1 `GET /`

返回 `static/index.html`。页面三态：空闲、检测中、结果可用。失败和中断附在结果可用态上，用摘要条区分，不另做第四套布局。

### 7.2 `GET /api/home`

无查询参数。返回当前运行批；若空闲则返回最近一批。没有历史时 `run` 为 `null`。

```json
{
  "session_token": "仅首页首次需要时可由 HTML 注入，此接口不重复发令牌",
  "run": {
    "run_id": "20261202T155501-a1b2c3d4",
    "status": "running",
    "phase": "pairs",
    "phase_label": "逐对检测",
    "image_count": 2,
    "rejected": [{"filename": "坏图.jpg", "reason": "无法解码"}],
    "pair_done": 0,
    "pair_total": 1,
    "hit_count": 0,
    "undetermined_count": 0,
    "failed_count": 0,
    "pending_count": 1,
    "error_summary": "",
    "zip_ready": false,
    "started_at": "2026-12-02T15:55:01"
  }
}
```

轮询：`running` 时 1 秒；`completed`、`failed`、`interrupted`、空闲时 5 秒。页面隐藏时用 `document.visibilityState` 暂停。

### 7.3 `POST /api/run`

`multipart/form-data`：

- `files`：重复字段，多文件。
- `request_token`：前端 `crypto.randomUUID()`，同一次点击重试必须复用同一个值。
- 可选：`channel`（`gray`|`green`）、`min_display_ratio`（0 到 1）。缺省用配置。

成功 `202`：

```json
{"run_id": "20261202T155501-a1b2c3d4", "pair_total": 1, "image_count": 2}
```

| 状态 | 条件 |
| --- | --- |
| 409 | 已有 `running` 任务。响应体带原 `run_id`，不新建线程 |
| 409 | 相同 `request_token` 已经创建过。返回当时的 `run_id` |
| 400 | 有效图片少于 2、超过 200、或声明的参数非法 |
| 413 | 单文件或合计体积超限 |

导入校验在持锁后、启动线程前做完。校验失败不占用「运行中」状态。部分文件无效但有效图片不少于 2 张时仍 `202`，无效文件出现在 `/api/home` 的 `rejected`。

开始后参数冻结。之后再改页面上的灵敏度，只保存在浏览器，下次 `POST /api/run` 才生效。比例筛选不走这个接口。

### 7.4 `GET /api/results`

查询参数：`run_id` 必填，`offset` 默认 0，`limit` 默认 24、最大 100，`q` 文件名子串，`min_ratio` 覆盖展示阈值，`tier` 可选 `high`|`review`。

```json
{
  "run_id": "...",
  "total": 3,
  "offset": 0,
  "limit": 24,
  "anomalies": {
    "undetermined": [{"pair": ["a.png", "b.png"], "reason": "纹理不足"}],
    "failed": []
  },
  "items": [
    {
      "result_id": "res_0017",
      "filename_a": "图一.png",
      "filename_b": "图二.png",
      "tier": "high",
      "tier_label": "高一致性",
      "transform": "similarity",
      "transform_label": "平移/相似",
      "ratio_a": 0.3158,
      "ratio_b": 0.3158,
      "thumb_a": "/download/{run_id}/thumb_img_...",
      "thumb_b": "/download/{run_id}/thumb_img_...",
      "overview": "/download/{run_id}/overview_res_0017",
      "crop": "/download/{run_id}/crop_res_0017",
      "metrics": {"inliers": 2091, "texture_ncc": 0.994}
    }
  ]
}
```

`run_id` 不属于当前或最近一批时返回 404。下一批开始后，首页只问最新 `run_id`；旧目录仍留在磁盘，但不从首页列出。

筛选在已经写入的命中上过滤，不重新检测。详情指标放在条目里，前端默认折叠，不另做详情路由。

### 7.5 `GET /download/{run_id}/{file_id}`

`file_id` 只查 `manifest.json` 的文件表，解析为该 run 目录内的真实路径。禁止 `..`、绝对路径和符号链接逃逸。路径规范化后必须仍以该 run 目录为前缀。

查询参数 `disposition=inline|attachment`，默认预览用 inline，下载按钮用 attachment。

ZIP 的 `file_id` 固定为 `bundle`。任务在 `export` 阶段准备 ZIP；未完成时 409，正文说明仍在整理。单张对照图在该对落盘后即可下载。

未知 `file_id` 返回 404，不区分「不存在」和「越权路径」，避免探路。

## 8. 首页交互

单文件 `index.html` + `app.js` + `app.css`，无构建步骤。字体用仓库内 `assets/fonts` 的 woff2，通过 `/static/fonts/...` 提供。

布局自上而下：

1. 标题与一行说明。
2. 空闲：拖放区与「选择图片」。选择后显示缩略图、文件名、宽高、删除按钮。高级参数用 `<details>` 折叠，内含通道和展示阈值。主按钮「开始检测」。有效图片不足 2 张时按钮禁用。
3. 检测中：阶段名、`pair_done/pair_total`、进度条、命中数。开始按钮禁用。已完成的卡片区继续追加。
4. 结果：筛选（文件名、最小比例、仅看待核对）。卡片含文件名、两侧比例、变换类型、红框缩略图。点击打开叠层，显示全图对照与局部对照，局部对照旁若有配准预览则并排并标注。按钮：「下载此对照图」「下载全部结果」。
5. 异常：默认收起的「无法判断 / 失败」列表。
6. 结束后主按钮恢复为「开始新的检测」。再次选择图片会清空页面上的旧卡片，但不会删磁盘上的旧 run。

前端在 `sessionStorage` 保存 `run_id`。刷新后先 `GET /api/home`，以服务端为准；服务端正在跑或最近一批与本地不一致时，以服务端为准。

多标签页：两个页面都能看进度；只有先拿到锁的 `POST /api/run` 成功，另一个得到 409 后改为轮询已有任务，不静默再试。

## 9. 检测流水线

工作线程对冻结后的图片列表执行下列顺序。除快速路径外，一对图片必须跑完原朝向和镜像分支后，才允许记「无符合条件的重复」。相似变换失败不能跳过非刚性分支。

### 9.1 导入与预处理

1. 为每个上传生成 `image_id`，原始字节先写入临时文件再校验。
2. 拒绝：扩展名不在允许集合、体积超限、Pillow 无法解码、像素超限、动画帧（只拒绝多帧，不做抽帧）。
3. `ImageOps.exif_transpose` 后保存为 PNG 原图副本。用户原始文件不改。
4. 有 Alpha 时以黑底合成 RGB，`alpha_composited=true`。透明像素在检测掩膜中标为无效。
5. 缩略图最长边 320。
6. 检测图：最长边缩放到不超过 2400，记录 `scale_x/scale_y`。灰度用 OpenCV `COLOR_RGB2GRAY`；绿色通道直接取 G。
7. 可选的 CLAHE 只作用于检测图副本，对照图仍用未增强的原分辨率 RGB。
8. 近乎恒定的黑边、透明区不参与描述子保留：响应值过低的关键点丢掉。

内容哈希在 EXIF 校正前对原始字节计算，用于「两个不同文件名但是同一文件」的快速路径。校正后的像素另算 `pixel_hash`，防止相同像素、不同容器被漏掉；两个哈希任一相同都可走整图重复快速路径。

### 9.2 特征缓存

每张图、每个分支只提一次 SIFT。

分支：

- `original`
- `flip_h`：水平翻转检测图后提取，关键点 x 映射回未翻转坐标：`x' = width - 1 - x`
- `flip_v`：同样处理 y

不把原图描述子拿去和「手工取负的坐标」冒充镜像描述子。水平翻转加旋转由 `flip_h` 特征加上相似变换里的旋转覆盖；垂直翻转同理。两分支都命中时，把区域投回原图后算重叠，保留内点更多、纹理相关更高的一条。

缓存文件：`features/{cache_key}.npz`，内含 `keypoints`（x, y, size, angle, response）和 `descriptors`。

缓存键材料：`pixel_hash`、分支名、通道、检测图宽高、CLAHE 是否开启、OpenCV 版本、`SIFT_PARAMS`、软件 `__version__`。用 SHA-256 截断成文件名。命中缓存则跳过提取。缓存放在 `data_root/feature-cache/`，跨 run 复用；run 目录只存引用，避免 200 张图重复占空间。

SIFT 参数先用 OpenCV 默认值。阶段一如果荧光样例内点远低于文档中的 2091，再只调整对比度阈值，并记入算法版本。

### 9.3 描述子匹配与相似变换

对一对图片的每个适用分支（A 的 original 对 B 的 original；A 的 original 对 B 的 flip_h；A 的 original 对 B 的 flip_v）：

1. `BFMatcher` KNN，`k=2`，最近邻比率 `0.70`。描述子数量小于 2 时该分支直接结束。
2. 双向一致性：A→B 与 B→A 都保留的点对才留下。
3. 按目标点距离做一次粗去重，避免同一关键点被重复计数。
4. `cv2.estimateAffinePartial2D`（相似变换：平移、旋转、均匀缩放）做 RANSAC，重投影阈值 4 个检测图像素。
5. 内点不少于 20，内点占清洗后匹配的比例不少于 0.50，且内点覆盖不少于 3 个网格（8×8 划分检测图）。
6. 通过则进入区域估计；不通过则该分支无相似解，继续非刚性。

三个分支都没有相似解时，仍然进入非刚性，不能记成「无重复」。

### 9.4 非刚性分支

输入是比率和双向约束之后的对应点，即使它们撑不起一个全局相似变换。

1. 将检测图分成 8×8 网格。每格保留空间上相互邻近、位移方向一致的对应点。孤立点（邻格没有支持）先标为弱证据。
2. 至少若干格（起点：4 格，且构成一个 4 连通块）才建立形变候选。格子数在阶段一校准。
3. 对应点分成拟合集与验证集，例如按网格交错抽取，禁止同一点既拟合又验证。
4. 用拟合集估计 A→B 的位移场。默认先实现薄板样条（SciPy `RBFInterpolator`，`kernel="thin_plate_spline"`）。控制点过多时每格最多保留响应最强的固定数量（起点 8），保证 200 张批量时单对耗时可控。
5. 拒绝条件：最大位移超过短边的配置比例；局部雅可比拉伸超过 `max_local_stretch` 或出现折叠（雅可比行列式小于等于 0）；验证集前向误差超阈值；B→A 再映回的点偏离原位置。
6. 通过几何的区域还要做纹理复核：把 A 的有效掩膜经位移场 `remap` 到 B，在网格上算归一化相关。相关只作辅助，不能单独判重复。近常数黑块不参与相关。
7. 若种子点不够，且重复面积可能大于展示阈值，启用一次多尺度局部块搜索（检测图金字塔上的相位相关或归一化块匹配）。搜索只在阶段一证明「SIFT 种子不足但块搜索能找回已知形变场」后才进入默认路径。其候选仍走第 5、6 步。
8. 纹理不足、位移或拉伸超出已配置范围：该对记为无法判断，原因写明「超出已验收形变范围」或「纹理不足」。不要记成确认无重复。
9. 全部分支完成且没有任何候选通过验证，才记为无重复（不写入结果卡片，只增加已处理计数）。

镜像加非刚性：在 `flip_h` 或 `flip_v` 坐标系中做上述形变，输出前把掩膜和框乘回原图坐标。`transform` 记为 `mirror_nonrigid`。

### 9.5 重复区域

所有几何都在检测图上计算，通过后用 `scale_x/scale_y` 映回原图。掩膜最近邻放大，多边形顶点按比例放大。面积在原图掩膜上用像素计数，边界像素按覆盖率折算，避免用外接矩形。

两类区域：

- **相同视野重叠**（全局相似或全局镜像相似成立，且内点分布到重叠区的多数网格）：把图 A 的有效边界经变换映到图 B，与图 B 有效边界求交，再映回 A。交集网格逐格做纹理检查，失败的格子从两侧掩膜挖掉。挖掉后若区域碎成多块，只保留面积最大的一块 4 连通域。
- **局部图块**：全局交集明显大于内点分布时，不用整片交集。以通过验证的网格及其 4 邻域中纹理也通过的格子构成掩膜。没有匹配证据的背景不算重复。

首版一对只保留一块主区域。主区域边缘网格纹理勉强通过时 `tier=review`，框仍画，但页面标明待核对。证据不足以闭合一块连续区域时整体改为无法判断，不画大框。

面积：

```text
ratio_a = S1 / (W1 * H1)
ratio_b = S2 / (W2 * H2)
score_ratio = min(ratio_a, ratio_b)
```

非刚性两侧面积允许不同。默认卡片展示 `score_ratio >= min_display_ratio` 的命中；低于阈值的命中仍写入 `results.json`，前端把阈值调低后能看到。

对应点标注：从内点或形变验证点里选最多 3 对，要求落在最终掩膜内且彼此分开。点位必须来自真实匹配。全图对照上用 A、B、C 标在两侧原朝向坐标，镜像时不能标在翻转预览上就算完成。

### 9.6 档位

| 档位 | 条件（起点，阶段一可收紧） |
| --- | --- |
| 高一致性 | 内点、网格覆盖、重投影或形变验证集、纹理相关全部通过，且掩膜边界格子失败率低 |
| 待核对 | 几何通过但边界格子不稳，或相关只是中等，或主区域占候选交集的比例偏低 |
| 无法判断 | 有一些对应但验证不足以支持或否定 |
| 失败 | 该对抛出未预期异常 |
| 无重复 | 各分支干净地没有通过验证的候选 |

高一致性不是概率。页面文案使用「高一致性」「待核对」。

### 9.7 绘图与导出

全图对照：画布宽度为两图宽度之和加中间缝，高度为较高者加顶栏。左 A 右 B，顶栏写文件名、「图一/图二」和各自百分比。重复区域画 3 像素红色外接矩形。旋转或非刚性时再用 1 像素红线画掩膜轮廓。中文用仓库自带字体（Noto Sans SC 的可再分发子集，或同许可证的 OFL 字体），不用系统字体。

局部对照：按外接矩形在原图上裁切，外扩 8 像素，仍保持原朝向。镜像、旋转、非刚性另生成一张配准预览，角标写明方向或「已做形变校正，非原图」。

ZIP 结构：

```text
overview/*.png
crops/*.png
results.csv
results.json
manifest.json
```

ZIP 内路径只用 `result_id` 和 `image_id`，不用用户文件名，防止 `../` 或绝对路径。CSV 列与 JSON 字段一致，文件名列按 RFC 4180 引用。`manifest.json` 记录软件版本、OpenCV 版本、参数、`run_id`、文件表。

导出复用已有 PNG 和 JSON，不重新匹配。

## 10. 并发、恢复与安全

```text
创建锁
  └─ 若 status==running：返回 409
  └─ 若 request_token 已用过：返回当时的 run_id
  └─ 校验文件；失败则释放锁并 400/413
  └─ 写入 CurrentRun(status=running)
  └─ 启动唯一 worker 线程
worker 结束：status=completed|failed，释放运行标志
进程启动：若磁盘上 state.json 的 status 仍为 running
          改为 interrupted，不启动线程
```

锁用 `threading.Lock`。工作线程设为 daemon：进程退出时计算中断，已 `replace` 的结果保留。不提供取消 API。

单张图片预处理失败：该图标记 `rejected`，所有涉及它的对记为失败原因「图片不可用」，其他图继续。单对异常：捕获后记 `failed`，线程继续。磁盘满、状态文件写失败、线程顶层异常：`status=failed`，`error_summary` 一句话，栈写入日志文件 `{data_root}/logs/app.log`。

下载与预览只经 file_id。日志不记录图片像素。运行期无外网请求；断网验收时可以拔掉网络或用防火墙观察进程无远端连接。

首页字符串一律不当 HTML 解析。错误原因白名单化：`无法解码`、`超过大小限制`、`超过像素限制`、`格式不支持`、`文件为空`，再加一对一的异常短句，不把异常对象的原始消息直接回显。

## 11. 样例与验收指标

### 11.1 荧光平移样例（门禁）

两图均为 2448×2048。绿色通道。期望近似区域：

- 图一 x∈[760, 2448)，y∈[0, 938)
- 图二 x∈[0, 1688)，y∈[1110, 2048)
- 比例约 31.58%
- 参考平移：x 减少约 760，y 增加约 1110
- 参考相关约 0.994（只描述这块整数平移裁切，不是算法准确率）

通过条件：

- 命中这一对，左图为图一、右图为图二。
- 区域与上述矩形的交并比在原图像素上计算。边界偏差不超过 15 像素，且两侧比例与 31.58% 的差不超过 1 个百分点。
- 若最终区域定义与这段矩形不完全相同，以标注掩膜的交并比为准，15 像素只约束外接边界。

此样例只证明平移重叠。镜像和非刚性必须另有样本，不能用这一对代替。

### 11.2 可控样本

用脚本从原图生成，保存真实单应（此处实为相似变换或已知位移场）和区域掩膜：

- 平移、旋转、缩放、亮度
- 水平镜像、垂直镜像、镜像加旋转
- 局部平滑弹性拉伸（已知位移场）
- 仅重复图块形变、其余画面不同
- 镜像加局部形变

负样本：无关但外观相似的纹理、纯黑、低纹理、仅共享背景不共享内容。

调参图与验收图必须来自不同原图。禁止一张原图的派生图同时出现在两个集合。人工标注有争议的对单独放在 `disputed/`，不进精确率分母，直到复核完成。

规模下限：至少 30 个正对、100 个易混淆负对。正样本要覆盖每个新增分支。阶段一结束前写出各类召回率和区域交并比门槛；在那之前配置里的阈值只是起点。

统计：

- 图片对精确率、召回率
- 命中区域与真值掩膜的交并比（两侧分别报）
- 无法判断占比
- 正样本被标为无法判断算漏检分析，不允许靠大量「无法判断」抬高精确率

非刚性筛选漏掉的正样本计入总召回，不只报告「进入了形变验证的那些」。

### 11.3 功能验收清单

macOS 与 Windows 都做：

- 5 张有效图产生 10 个图片对（日志或 state 中的 `pair_total`）
- 同名文件不覆盖；中文文件名在页面、PNG 顶栏、CSV 中可读
- 损坏文件单独出现原因，其余图仍可开跑
- 只有 1 张有效图时不能开始
- 刷新首页后进度和已有卡片还在
- 检测中双击或第二标签页得到 409，磁盘上只有一个新 run
- 结束后能开始下一批；上一批目录还在且文件不被覆盖
- PNG、ZIP 内 CSV、JSON 的比例和文件名一致
- 断网时页面与检测仍可用
- 重启进程后，未完成 run 显示已中断，已写出的对照图仍能打开

### 11.4 性能记录

不承诺秒数。两台固定机器上记录：图片数、尺寸、对数、导入、特征、普通匹配、镜像、非刚性、导出的耗时和峰值内存。确认检测时首页轮询仍在 1 秒量级返回。确认第二批能命中特征缓存。结果写入 `docs/perf-baseline.md`（验收时再添加，当前不建空文档）。

建议首批性能探点：荧光样例 1 对；20 张 2000 像素级图片（190 对）；若时间允许再跑 50 张。200 张全量不作为阶段一阻塞项，但特征缓存和逐对结构必须按 19900 对设计（流式计数，不要把所有无重复对的调试图放进内存）。

## 12. 分阶段实施

整体按 2 至 4 周估计。阶段一结束前允许调整后续工期。原「2 至 4 天」只适用于平移原型，不作为本计划工期。

工作日是一人全职的粗算，用于排序，不是合同工期。

### 阶段 0 — 工程骨架（0.5 天）

完成定义：`uv run img-copy-detector` 能在本机打开首页；`uv run pytest` 能收集测试；`.venv` 不进 git。

| 序号 | 工作 | 产出 |
| --- | --- | --- |
| 0.1 | 已完成：Python 3.12、`pyproject.toml`、`uv.lock`、`.venv` | 新环境执行 `uv sync --frozen` |
| 0.2 | `main.py` 读配置、绑定 `127.0.0.1:0`、打印 URL | 终端地址 |
| 0.3 | 挂上空首页和五条路由的 501 或最小实现 | 路由清单 |
| 0.4 | `.gitignore`：`.venv/`、`data/`、`__pycache__/`、`dist/` | |
| 0.5 | 两份启动脚本只调用 `uv` | `scripts/` |

### 阶段 1 — 算法验证与样本定义（5 至 8 天）

这是排期校准点。先写检测库，不接完整首页。测试可直接调用 Python 函数。

| 序号 | 工作 | 完成定义 |
| --- | --- | --- |
| 1.1 | 预处理：EXIF、Alpha 黑底、检测缩放、灰度/绿色、无效掩膜 | 单元测试覆盖方向和透明通道 |
| 1.2 | SIFT 与三分支缓存，坐标可逆 | 翻转后再映回，关键点误差 0 像素（整数坐标） |
| 1.3 | 相似变换匹配 | 荧光样例达到第 11.1 节门禁；用绿色通道 |
| 1.4 | 生成可控样本脚本 | 真值掩膜与位移场落在 `tests/fixtures` 或 `data/generated` |
| 1.5 | 镜像分支与区域去重 | 水平、垂直、镜像加旋转的可控样例命中，框在未翻转原图上 |
| 1.6 | 薄板样条原型，对照分片仿射 | 选定一种，写入 `mapping.method`；另一种的失败原因记在阶段结论 |
| 1.7 | 局部块搜索只做对比实验 | 决定默认开或关；若开，必须重跑召回而不是只报通过子集 |
| 1.8 | 冻结可检出范围：位移比例、拉伸、最小面积、纹理 | 更新 `config.py` 默认值，并在本文第 5 节记录最终数 |
| 1.9 | 划定调参集/验收集，给出召回、精确率、交并比门槛草案 | 门槛写入 `tests/acceptance/thresholds.toml`，未达标的分支标为不能交付 |

阶段一若显示非刚性在真实荧光图上不稳定，后续仍交付「无法判断」而不是放宽到误报。工期往 4 周侧调整，并在 README 写明已验收的形变范围。

### 阶段 2 — 单任务首页（2 至 4 天）

| 序号 | 工作 | 完成定义 |
| --- | --- | --- |
| 2.1 | 导入校验、同名不覆盖、拒绝原因 | API 测试：坏文件 + 两张好图仍能 202 |
| 2.2 | `CurrentRun`、锁、`request_token`、409 | 并发两个 POST 只有一个 run 目录 |
| 2.3 | 工作线程阶段与 `state.json` | 刷新 `/api/home` 与内存一致 |
| 2.4 | 首页上传、缩略图、删除、折叠参数、进度条 | 手动点选能跑荧光样例 |
| 2.5 | 结果轮询、筛选、卡片与叠层 | 筛选不触发新检测 |
| 2.6 | 会话令牌与 Origin 校验 | 其他 Origin 的 POST 被拒绝 |

检测中首页仍能返回 `/api/home`。用一次 20 张图的手动试验确认不会把特征阶段显示成完成。

### 阶段 3 — 对照图、导出与恢复（2 至 3 天）

| 序号 | 工作 | 完成定义 |
| --- | --- | --- |
| 3.1 | 全图红框、中文字体、两侧比例标注 | 荧光样例左右方向正确 |
| 3.2 | 局部裁切与配准预览标注 | 镜像样例的框在原朝向图上 |
| 3.3 | 面积来自掩膜的回归测试 | 构造旋转矩形，比例不等于外接矩形比例 |
| 3.4 | CSV、JSON、manifest、安全 ZIP | 解压路径无用户文件名；与 PNG 一致 |
| 3.5 | file_id 白名单下载 | `../` 与绝对路径 404 |
| 3.6 | 进程重启把 running 改成 interrupted | 已写 PNG 仍可下载 |
| 3.7 | 单对异常与磁盘写入失败 | 线程不挂死；摘要只有一句话 |

下一批新 `run_id`，旧目录保留。用测试断言旧文件的哈希不变。

### 阶段 4 — 双平台与独立样本（2 至 4 天）

| 序号 | 工作 | 完成定义 |
| --- | --- | --- |
| 4.1 | 在 Windows x64 用 `uv sync --frozen` 安装并跑阶段 1 的验收测试 | 记录机器、系统版本、架构 |
| 4.2 | macOS 同样跑一遍；若开发机已是 Apple Silicon，Intel 或另一架构至少安装启动一次，做不到时在交付说明里写明未覆盖的架构 | 兼容性结论写进 README |
| 4.3 | 第 11.3 节清单逐条勾选 | |
| 4.4 | 独立验收集出精确率、召回率、交并比、无法判断比例 | 低于阶段一门槛则不能称为首版完成 |
| 4.5 | 性能数字 | `docs/perf-baseline.md` |
| 4.6 | README：安装、启动、限制、形变不承诺的范围、输出目录怎么手工清理 | |

双击安装包不在本阶段。

## 13. 测试要求

算法测试不启动服务器，使用临时目录和合成小图，单测应在秒级结束。荧光原图测试标记 `@pytest.mark.sample`，没有 `data/samples` 时跳过，避免 CI 依赖私有图片。

最低覆盖：

- 预处理、坐标映射、镜像反映射、掩膜面积：针对这些模块行覆盖不低于 70%
- API：409、400、下载越权、重启中断：有直接用例
- 一个旋转样例证明比例不是外接矩形面积
- 一个镜像样例证明框画在原图而不是翻转预览

`uv run pytest --cov=img_copy_detector --cov-report=term-missing` 作为本地检查。阶段一之前不把覆盖率门禁放进失败条件，避免为凑数写空测试；阶段二结束时核心模块应达到上述 70%。

## 14. 日志与可复查性

使用标准库 `logging`，文件在数据目录，控制台同时输出启动地址和阶段切换。每对默认只记 `result_id`、档位、分支、耗时。调试开关 `IMG_COPY_DEBUG=1` 才保存中间匹配图。

`results.json` 与 manifest 含：

- `img_copy_detector.__version__`
- `mapping.method`（如 `similarity-ransac-v1`、`tps-v1`）
- OpenCV 与 NumPy 版本
- 本次冻结参数

同一输入、同一版本、同一参数应得到同一 `tier` 和接近的区域。RANSAC 固定 `random.seed` 来自 `run_id` 的哈希，保证一批内部可复现。

## 15. 风险与对策

| 风险 | 对策 |
| --- | --- |
| 非刚性把相似细胞硬对齐 | 拟合点与验证点分离；纹理相关；超限返回无法判断 |
| 19900 对过慢 | 特征只提一次；无重复对不存大 JSON；非刚性仅在有局部网格支持时拟合；阶段四用 20/50 张探点决定要不要加粗筛 |
| Windows 文件占用导致原子替换失败 | 关闭句柄后再 `os.replace`；替换失败则整批 failed |
| 中文在 OpenCV `putText` 中是问号 | 用 Pillow 加自带字体绘制顶栏，再交回数组 |
| 绿通道默认影响普通照片 | 默认灰度；样例验收显式传 `channel=green` |
| 只调参不验收 | 调参集与验收集分原图；门槛写在独立 toml |
| SIFT 在低纹理荧光图上种子不足 | 阶段一决定是否启用块搜索；启用则重算总召回 |

## 16. 实现顺序建议

阶段 0 完成后，按下面的依赖写代码，避免先做页面再返工算法字段：

1. `preprocess` 与坐标缩放。
2. 荧光样例的相似变换命中（命令行或 pytest 即可）。
3. 区域掩膜、面积、红框图，先打通「一对图 → 一张对照 PNG」。
4. 镜像分支。
5. 非刚性与无法判断。
6. 再把同一套函数接进 worker 和五条路由。
7. 最后 ZIP、重启恢复和双平台清单。

接口字段以第 6、7 节为准。若阶段一的形变表示必须从控制点改成采样网格，只扩展 `mapping`，不增加新的对外路由。

## 17. 文档修订

阶段一结束时更新本文：

- 选定的形变方法与 `mapping.method` 版本号
- 最终位移、拉伸、面积范围
- 各类召回率与交并比门槛
- 块搜索默认开启还是关闭
- 若 Windows 或某种 macOS 架构未跑通，写明原因和剩余动作

在那之前，第 5 节的数值都是起点，检测结果页必须仍能对超限样本给出「无法判断」，而不是画一个确定性的大框。
