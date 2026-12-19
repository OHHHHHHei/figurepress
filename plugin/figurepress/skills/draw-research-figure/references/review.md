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
| `edge_crossing` | 线段穿过无关节点内部 |
| `detached_endpoint` | 带绑定信息的端点缺少目标或偏离目标 |
| `misalignment`、`uneven_spacing` | 至少三个相近的同尺寸节点可能未对齐或间距不一致 |

`counts` 给出各项总数。`issues` 默认最多返回 30 条，包含对象 ID、修改建议和部分参考参数。`truncated` 表示还有更多结果。`skipped` 列出缺少显式坐标等无法定位的对象。工具不修改文件。

排版检查是启发式估算。Pillow 与 fontconfig 可用时按本机字体估算文字宽度。缺少字体列表时返回 `font_check` 提示，字体族检查无法确定所有字形是否可显示。旋转、自动换行、母版继承和刻意重叠的图元需要核对实际预览。只修正确认有误的部分。

## 预览指定位置

`render_preview` 接受 `slide` 或 `page`。裁切时选择 `region:[x,y,w,h]` 或 `ids`，使用 96 dpi 页面坐标。可选 `padding` 默认为对象范围外 12 像素或指定区域外 0 像素。`width` 为裁切前整页渲染宽度。

```json
{"source":"/work/figure.pptx","slide":2,"ids":["4","7"],"padding":18,"width":1600,"output":"/work/detail.png"}
```

PPTX 使用 LibreOffice 与 Poppler，draw.io 使用 draw.io Desktop，SVG 使用 resvg 或 rsvg-convert。draw.io 和 SVG 局部裁切还需要 Pillow。区域预览减少返回的图像范围，原生渲染器仍可能转换整份文档。

```sh
python3 plugin/figurepress/cli.py inspect-pptx out/components.pptx --compact --query Fusion
python3 plugin/figurepress/cli.py validate examples/components.json --limit 10
python3 plugin/figurepress/preview.py out/components.drawio --ids n-branches --output out/detail.png
```
