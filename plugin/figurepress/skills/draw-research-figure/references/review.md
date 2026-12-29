# 定位、检查和预览

## 先看随图返回的内容

MCP 的 `render_figure`、`render_svg_reference` 和 `edit_scene` 先返回 JSON，再附长边至多 1120 像素的场景预览。预览使用 resvg，直接在内存生成，不改变输出格式。客户端可传 `inline_preview:false` 跳过图片。`review.preview_unavailable` 说明未能生成预览的原因，已成功写出的文件仍可使用。

`review.counts` 统计文字溢出、物体重叠、穿线、重复线段和出界等可能问题，`issues` 最多给出 4 条示例。传入 `target_width_mm` 时也会检查印刷字号与层次。需要更多定位信息时再用 `validate_figure`。

检查现有文件时，`render_preview` 会附上保存的预览，`preview_diff` 会在生成对照图后附上该图。二者也支持 `inline_preview:false`。场景缩略图能帮助检查构图，最终换行和手工编辑效果要看对应原生文件的预览。

对比度检查取文字框自身的实色填充，透明框按绘制顺序取中心点下的实色或页面底色。填充路径和闭合多边形按文字中心是否落在轮廓内估算，曲线经分段采样。图片、渐变和局部遮挡仍需看图。用 `render_preview` 的 `grayscale:true` 单独生成灰度 PNG，原文件保持原色，需要 Pillow。

`validate_figure` 和三种场景生成工具接受 `required_text`。例如 `["T ≤ 2","T > 2"]` 会检查两个分支的条件。每个短语在单个标签内区分大小写与运算符，连续空白按一个空格匹配。缺失时 `missing_text` 报告 `expected`。命令行可用 `validate figure.json --required-text "T ≤ 2" "T > 2"`。图中的位置、条件与分支是否对应以及推论是否成立仍需对照原材料。

### 核对数值属于谁

`expected_labels` 把对象 ID 映射到来自材料的完整标签。它与 `required_text` 可同时传给上述工具。场景展开后用完整 ID，检查原生文件时先用 inspect 获取本页实际 ID。检查单个文字框或形状的标签。场景里的 `line.label` 展开为独立文字框，例如连线 `e` 的标注用 `{"e-label":"T ≤ 2"}` 核对。大小写、运算符和小数位有意义，换行空白按上面的短语规则处理。缺少对象或内容不符报 `label_mismatch`。

```sh
python3 plugin/figurepress/cli.py validate examples/edge-filter.json --expected-labels '{"before-a-weight":"0.12","before-b-weight":"0.74"}'
```

核对值应独立取自原始材料。即便两个数字都出现在图中，位置互换也应报错。再看图核对条件。阈值为 ≥ 0.30 时，A、D 的边应消失，B、C 的边应保留，恰好等于 0.30 也应保留。文字匹配无法判断连线是否表达这个规则。

## 查找对象

`inspect_pptx` 和 `inspect_drawio` 支持以下可选参数。默认返回所选页的完整对象。首次查找时优先使用关键词或精简列表，只对需要修改的对象读取完整样式。

- `query` 在 ID、名称、标签和表格文字中进行不区分大小写的子串搜索。可与 `ids` 取交集。
- `fields` 只返回指定的顶层字段，例如 `["id","geometry","style"]`。
- `compact:true` 把字段名集中到 `columns`，每个对象只返回一行值。PPTX 默认提供 ID、名称、标签，draw.io 默认提供 ID、标签。和 `fields` 一起使用时，缺少的值用 `null` 表示。

```json
{"source":"/work/figure.pptx","slide":2,"query":"Encoder","fields":["id","geometry"]}
```

## 检查质量

`validate_figure` 接受 `scene`、`scene_path` 或 `source` 三者之一。`source` 支持本地 PPTX、draw.io 和可导入的 SVG。PPTX 的 `slide` 从 1 开始，draw.io 的 `page` 是页面名称。默认检查下表各项。已知插图的最终宽度时，传入 `target_width_mm` 增加论文版面检查。用 `checks` 筛选希望收到的提示。

```json
{"source":"/work/figure.drawio","page":"Overview","checks":["edge_crossing","overlap"],"limit":10}
```

| 检查项 | 含义 |
|---|---|
| `low_contrast` | 可测文字与实色背景的亮度对比低于 3∶1，报告对比值和两种颜色 |
| `outside_canvas` | 对象或路径超出页面 |
| `text_overflow` | 估计文字超出文字框或表格单元格。场景和 PPTX 表格返回从 1 开始的 `row`、`column`，draw.io 返回单元格 ID |
| `dataset_mismatch` | 同一页显式绑定的类别或数值不一致。核对 `dataset`、`index`、`field` 和 `copies`，PPTX 的 `/xlsx` 表示内嵌工作表 |
| `missing_font` | 本机字体列表中没有指定的字体族 |
| `overlap` | 文字可见范围或形状边框可能重叠 |
| `missing_glyph` | 场景 PDF 的字体回退后仍然缺字。缺少 CairoSVG 时可能返回 `glyph_check` 能力提示 |
| `edge_overlap` | 直线或折线共用超过 1 像素的线段。同名 `bus` 允许共用 |
| `edge_crossing` | 线段穿过无关节点内部 |
| `detached_endpoint` | 带绑定信息的端点缺少目标或偏离目标 |
| `misalignment`、`uneven_spacing` | 至少三个相近的同尺寸节点可能未对齐或间距不一致 |

`data_status` 为 `consistent`、`inconsistent` 或 `unverifiable`。`unverified_data` 列出无法核实的数据对象。原生文件中的折线只保留绘制坐标和所用数据集名称，无法从中核实数值。修订共享数字时对原始 JSON 使用 `edit_scene`。缺少绑定或数据时，即使问题数为零，也不能据此认定各值一致。

`counts` 给出各项总数。`issues` 默认最多返回 30 条，包含对象 ID、修改建议和部分参考参数。`truncated` 表示还有更多结果。`skipped` 列出缺少显式坐标等无法定位的对象。工具不修改文件。

排版检查是启发式估算。Pillow 与 fontconfig 可用时按本机字体估算文字宽度。缺少字体列表时返回 `font_check` 提示，字体族检查无法确定所有字形是否可显示。旋转、自动换行、母版继承和刻意重叠的图元需要核对实际预览。只修正确认有误的部分。

## 论文版面检查

```json
{"scene_path":"/work/figure.json","target_width_mm":85}
```

CLI 的等价选项为 `validate figure.json --target-width-mm 85`。宽度指整张图在排版后的实际毫米数，包含留白。85 mm 仅为示例。省略时不进行下列检查。检查只产生建议，不能代替目标期刊的规范。

| 提示 | 依据与修正 |
|---|---|
| `small_text` | 正文估算小于 6 pt。按 `字号 × 目标宽度 × 72 ÷ (画布宽度 × 25.4)` 换算。检查普通标签、连线标签、表格和可测量的图表文字。 |
| `small_script` | 上下标估算小于 4.5 pt。按场景预览比例取基准字号的 72%，实际 Office 显示可能不同。 |
| `heavy_panel` | 非白色 `panel` 的外接矩形在页面内的并集超过一半。旋转和圆角可能使估计偏大。核对分区颜色是否传递信息。 |
| `excess_accent` | 超过 4 个对象显式标为 `accent` 时，核对强调处是否仍能解释同一主张。 |

`paper` 汇总印刷宽高、正文和上下标的最小磅值及低于建议值的对象数。未知字号或填充列入 `unmeasured`，无法从原生文档获取的样式不作推测。层次检查只统计显式标记的分区和重点。缺少这两种标记时，`hierarchy.status` 为 `unmarked`。

每类版面提示只报一次，`affected` 是涉及的对象数，`ids` 最多给出 5 个示例。小字提示的 `suggested_font_px` 是建议基准字号，扩大字号时也要给文字留出空间。遇到同类问题可把多处修改合成一次 `edit_scene`。按需预览修正过的局部。

## 预览指定位置

`render_preview` 接受 `slide` 或 `page`。裁切时选择 `region:[x,y,w,h]` 或 `ids`，使用 96 dpi 页面坐标。可选 `padding` 默认为对象范围外 12 像素或指定区域外 0 像素。`width` 为裁切前整页渲染宽度。

```json
{"source":"/work/figure.pptx","slide":2,"ids":["4","7"],"padding":18,"width":1600,"output":"/work/detail.png"}
```

`mode` 默认 `auto`。JSON 场景和 SVG 可用 `fast`，由 Python resvg 直接渲染目标像素区域。自动模式下，缺少内置渲染器时 SVG 可回退到命令行渲染。PPTX 和 draw.io 采用 `native` 模式，分别使用 LibreOffice 与 Poppler、draw.io Desktop，原生渲染器仍可能转换整份文档。draw.io 和外部 SVG 局部裁切还需要 Pillow。

`figurepress_status` 返回当前进程的 `runtime_version`、磁盘的 `package_version`、工具和渲染能力。可以传入 `expected_version` 和当前客户端显示的 FigurePress 工具名列表 `client_tools` 以检查差异。`python3 scripts/package_plugins.py --doctor` 仅检查新进程，已断开的会话需要重新连接。

```sh
python3 plugin/figurepress/cli.py inspect-pptx out/components.pptx --compact --query Fusion
python3 plugin/figurepress/cli.py validate examples/components.json --limit 10
python3 plugin/figurepress/preview.py out/components.drawio --ids n-branches --output out/detail.png
```

## 原生文件回写

在 PowerPoint 或 draw.io 中手动调整 FigurePress 文件后，先用 `inspect_changes` 比较原生文件和场景 JSON，再用 `sync_scene` 写回已确认的改动。匹配依赖对象名称和 draw.io 的 FigurePress 元数据，PPTX 内部数字 ID 变化不影响匹配。

用 `import_figure` 导入原生页面时，基本图形会保留旋转角度。请检查 `issues` 和 `skipped_objects`，了解旋转的组、合并单元格、复杂图表等内容的导入情况。

使用新的 `output` 前缀可以保留原稿。导入时，每页的 JSON 会在该页所选格式全部导出成功后写入。
