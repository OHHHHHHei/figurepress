# FigurePress v0.1.0 绘图耗时对照（历史记录）

2026-12-09，在 Apple M5、macOS 27.2.1、Node 24.14.0、Python 3.12.14 上比较 Scientific Illustrator v1.5.4 与 FigurePress 0.1.0。两版绘制同一张 960 × 720 像素的双列流程图，含一个标题、八个带标签的节点和六个绑定端点的箭头。

## 可编辑文件生成

单位为毫秒。P50 是中位数，P95 是按从小到大排列的第 `ceil(0.95 × N)` 个样本。倍数为原版 P50 除以新版 P50。

| 输出与进程状态 | 原版 P50 | 新版 P50 | 原版 P95 | 新版 P95 | P50 加速 |
|---|---:|---:|---:|---:|---:|
| PPTX，常驻进程 | 1541.933 | **0.521** | 1673.426 | 0.711 | **2959.56×** |
| PPTX，新进程首张 | 1736.592 | 21.218 | 1787.730 | 24.715 | 81.85× |
| draw.io，常驻进程 | 0.389 | 0.280 | 0.629 | 0.382 | 1.39× |
| draw.io，新进程首张 | 30.450 | 17.459 | 34.916 | 18.514 | 1.74× |

每种格式每版启动五次进程，每次从启动前计时到首次成功写出文件并收到 MCP 回复。第五次启动后再生成 20 张，每次写到新路径。单独统计从进程启动到 MCP 初始化应答的 P50，PPTX 为原版 28.149 ms、新版 20.349 ms，draw.io 为原版 26.922 ms、新版 16.949 ms。这些进程共享操作系统正常的文件缓存。

原版 PPTX 选用 WPS 的 OOXML 工作副本后端，调用 `powerpoint_new_presentation` 和一次 `powerpoint_draw_sequence`。`pacing_mode=fast`、`step_delay_ms=0` 和 `SCIENTIFIC_ILLUSTRATOR_POWERPOINT_SYNC=0` 使其直接在磁盘完成，无人工等待。工作副本已经是完整 PPTX，基准直接使用它。原版每个绘制操作启动一次 Python，重新载入并保存 PPTX。FigurePress 一次 `render_figure` 完成整页。原版 draw.io 的 `drawio_create_diagram` 也能一次接收所有节点和边，写出完整图时本身就已低于 1 ms。

每个样本计时结束后解析实际文件，核对画布尺寸、九段可编辑文字、字号和颜色、节点几何与底色、六条箭头的源与目标及端口。此表计时从两版已获得同一套对象描述开始。模型理解 PNG、规划布局、人工审阅、实时桌面操作都需要各自的计时样本。

## 包含幻灯片 PNG 预览

两版均先生成上表的 PPTX，然后用同一 LibreOfficeDev 26.8 headless 实例启动方式、独立临时配置目录导出 PDF，再用 Poppler 26.04 以 96 DPI 输出 960 × 720 PNG。计时从绘制请求开始，到 PNG 写好结束。

| 进程状态 | 样本数/版 | 原版 P50 | 新版 P50 | 原版 P95 | 新版 P95 | P50 加速 |
|---|---:|---:|---:|---:|---:|---:|
| 常驻 MCP，每张图启动渲染器 | 7 | 2583.195 | 744.268 | 2853.199 | 914.347 | 3.47× |
| 新 MCP 进程首张 | 3 | 2846.389 | 720.636 | 2975.992 | 720.770 | 3.95× |

实际 PPTX 的两张渲染图逐像素比较，RGB 通道平均绝对差为 1.09（量程 0 到 255），1.47% 的像素至少一个通道相差超过 32。按需输出真实预览时，桌面渲染器启动和转换占新版的大部分时间。

## 直接读取 SVG 参考图

FigurePress `render_svg_reference` 从本地读取参考图，解析几何与标签，构建十个可编辑对象，写成 PPTX 并返回 MCP 回复。常驻进程 20 次 P50 **0.561 ms**、P95 **0.860 ms**。新进程五次首张 P50 **18.623 ms**、P95 **24.256 ms**。生成文件保留十个 SVG 对象标识和五段文字。原版的 PPTX 接口接收对象绘制指令，此项仅列新版绝对耗时。[样例 SVG](../examples/reference.svg)

同一张 SVG 通过一次 `render_svg_reference` 直接写为 `.drawio`，常驻进程 20 次 P50 **0.415 ms**、P95 **0.542 ms**，新进程五次首张 P50 **20.350 ms**、P95 **26.212 ms**。每次都重新读取源文件。每个输出的五段文字均为独立可编辑标签，圆角矩形、菱形、椭圆均为原生图形，两支箭头按“站点 → 质检 → 序列”连接。检查同时核对了四个端点的方向。

## draw.io Desktop 导出 PNG

两版各用一次绘图工具调用生成相同的 15 对象 `.drawio`，再启动本机 draw.io Desktop 32.8.0，从实际文件导出整页 960 × 720 PNG。两边使用同一命令行程序，指定 `--export --format png --size page --width 960`。每次导出使用独立临时配置目录。计时包含文件生成、应用启动、渲染及 PNG 写入。

| 进程状态 | 样本数/版 | 原版 P50 (ms) | 新版 P50 (ms) | 原版 P95 (ms) | 新版 P95 (ms) | P50 加速 |
|---|---:|---:|---:|---:|---:|---:|
| 常驻 MCP，每张图启动 draw.io | 7 | 1951.187 | 1790.052 | 4060.446 | 2036.923 | 1.09× |
| 新 MCP 进程首张 | 3 | 1651.757 | 1833.518 | 1832.222 | 1950.348 | 0.90× |

每个 `.drawio` 均通过与文件生成测试相同的文字、形状、坐标和端口检查，且每个导出 PNG 均通过尺寸与非空画面检查。最后一对 PNG 的 RGB 通道平均绝对差为 1.43（量程 0 到 255），1.11% 的像素至少有一个通道相差超过 32。两版常驻生成 `.drawio` 都低于 1 ms，这组包含桌面应用启动的测量在秒级波动。

## 可编辑 draw.io 文件和快速 PNG 预览

从同一组 15 个对象的文字、几何与连线描述开始，同时交付 `.drawio` 和 960 × 720 PNG。原版先生成 `.drawio`，再调用 draw.io Desktop 32.8.0 导出 PNG。FigurePress 在一次 `render_figure` 请求中写出完整 `.drawio`，并用进程内的 resvg 0.2.0 将同一场景的 SVG 渲染为 PNG。计时涵盖两份文件写完，原始截图辨认和布局规划另需测量。

| 进程状态 | 样本数/版 | 原版 P50 (ms) | 新版 P50 (ms) | 原版 P95 (ms) | 新版 P95 (ms) | P50 加速 |
|---|---:|---:|---:|---:|---:|---:|
| 常驻 MCP | 7 | 1608.147 | **9.299** | 1643.956 | **9.536** | **172.94×** |
| 新 MCP 进程首张 | 3 | 1707.627 | 65.135 | 1740.840 | 130.691 | 26.22× |

单独追加测试新版 50 次常驻请求，中位数为 7.983 ms，P95 为 8.498 ms。追加五次从新进程绘制首张的中位数为 54.625 ms，P95 为 62.712 ms。对照测试的两个 `.drawio` 中均有九段可编辑文字和六条两端绑定的箭头。最后一对 PNG 的 RGB 通道平均绝对差为 4.06（量程 0 到 255），3.38% 的像素至少有一个通道相差超过 32。两版都要求用 draw.io Desktop 打开实际 `.drawio` 并导出时，请使用上一节的 1.09× 对照结果。

## 中文科研图直接导出 PDF

用 [降水示例场景](../examples/rainfall.json) 测量 FigurePress 直接导出单页 PDF。图中有 12 个对象，包含中文标题、流程框、连线、表格和柱状图。场景尺寸为 1000 × 520 像素，指定字体为 PingFang SC。

| 进程状态 | 样本数 | P50 (ms) | P95 (ms) |
|---|---:|---:|---:|
| 常驻 MCP | 50 | **4.882** | 5.375 |
| 新 MCP 进程首张 | 10 | 106.051 | 118.374 |

每次 `render_figure` 均从磁盘读取同一份 JSON，按场景生成 SVG，由 CairoSVG 2.9.1 转换成 PDF，写到独立路径，收到 MCP 回复时停止计时。首张包含进程启动、MCP 握手及首次加载 PDF 后端的时间。每次计时后使用 `pdftotext` 核对中文标题、流程标签和三个雨量数值。

## 复现

从 FigurePress 项目根目录运行。默认从同级的 `scientific-illustrator/` 读取原版源码，可用 `--upstream` 指向其他检出目录。两边使用运行脚本的同一 Python。比较原版 PPTX 需要 Python 3.10+ 和 `python-pptx`（本次为 1.0.2），比较原版还需 Node。PPTX 预览使用 `soffice` 和 `pdftoppm`，draw.io 预览使用 draw.io Desktop，两个 PNG 测试都使用 Pillow 检查导出。每次运行产生的工作副本和输出位于临时目录。

```sh
python3 bench/compare.py
python3 bench/compare.py --formats svg-reference --cold 5 --warm 20
python3 bench/compare.py --formats svg-to-drawio --cold 5 --warm 20
python3 bench/compare.py --formats pptx-preview --cold 3 --warm 7
python3 bench/compare.py --formats drawio-preview --cold 3 --warm 7
python3 bench/compare.py --formats drawio-fast-preview --cold 3 --warm 7
python3 bench/compare.py --formats drawio-fast-preview --engines figurepress --cold 5 --warm 50
.venv/bin/python bench/compare.py --formats rainfall-pdf --cold 10 --warm 50
```

快速预览两项命令还需要运行脚本的 Python 环境可导入 `resvg==0.2.0`。
