# 定位、检查和预览

## 查找对象

`inspect_pptx` 和 `inspect_drawio` 支持以下可选参数。默认返回所选页的完整对象。首次查找时优先使用关键词或精简列表，只对需要修改的对象读取完整样式。

- `query` 在 ID、名称、标签和表格文字中进行不区分大小写的子串搜索。可与 `ids` 取交集。
- `fields` 只返回指定的顶层字段，例如 `["id","geometry","style"]`。
- `compact:true` 把字段名集中到 `columns`，每个对象只返回一行值。PPTX 默认提供 ID、名称、标签，draw.io 默认提供 ID、标签。和 `fields` 一起使用时，缺少的值用 `null` 表示。

```json
{"source":"/work/figure.pptx","slide":2,"query":"Encoder","fields":["id","geometry"]}
```

## 检查质量

`validate_figure` 接受 `scene`、`scene_path` 或 `source` 三者之一。`source` 支持本地 PPTX、draw.io 和可导入的 SVG。PPTX 的 `slide` 从 1 开始，draw.io 的 `page` 是页面名称。默认检查全部项目，也可以指定 `checks`。

```json
{"source":"/work/figure.drawio","page":"Overview","checks":["edge_crossing","overlap"],"limit":10}
```

| 检查项 | 含义 |
|---|---|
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

`data_status` 为 `consistent`、`inconsistent` 或 `unverifiable`。`unverified_data` 列出未绑定的数据对象。缺少绑定或数据时，即使问题数为零，也不能据此认定各值一致。

`counts` 给出各项总数。`issues` 默认最多返回 30 条，包含对象 ID、修改建议和部分参考参数。`truncated` 表示还有更多结果。`skipped` 列出缺少显式坐标等无法定位的对象。工具不修改文件。

排版检查是启发式估算。Pillow 与 fontconfig 可用时按本机字体估算文字宽度。缺少字体列表时返回 `font_check` 提示，字体族检查无法确定所有字形是否可显示。旋转、自动换行、母版继承和刻意重叠的图元需要核对实际预览。只修正确认有误的部分。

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

已有 FigurePress 文件被 PowerPoint 或 draw.io 手动修改后，先调用 `inspect_changes` 比较场景 JSON 和原生文件。确认差异后调用 `sync_scene`，输出新的 JSON 和其他格式。也可以调用 `import_figure` 把一个页面转换成 FigurePress 场景。转换范围以 `issues` 为准，不支持的复杂图表、旋转对象、合并单元格和无法唯一识别的对象不会被猜测。

使用新的 `output` 前缀可以保留原始场景文件。对象名称和 draw.io 的 FigurePress 元数据用于稳定匹配，PPTX 内部数字 ID 变化不会影响匹配。

## Native writeback

After editing a FigurePress-generated PPTX or draw.io file manually, call `inspect_changes` to compare it with the scene JSON. Review the result, then call `sync_scene` to write supported changes into a new JSON scene and regenerate other formats. `import_figure` can convert a native page into a FigurePress scene. The `issues` field is the conversion boundary. Complex charts, rotated objects, merged cells, and ambiguous objects are reported instead of guessed.

Use a new `output` stem so the original scene remains unchanged. Object names and FigurePress draw.io metadata provide stable matching when native numeric IDs change.
