# 场景格式

`width`、`height`、坐标、线宽以及字号都用 96 dpi 的像素。原点在左上角，`items` 从后往前叠放。PPTX 的宽和高各支持 96 到 5376 像素。一个场景对应一张图、一页幻灯片。

```json
{
  "width": 760, "height": 280, "background": "#FFFFFF",
  "defaults": {"fontFamily": "Arial", "fontSize": 18},
  "items": [
    {"id":"station","kind":"roundRect","x":50,"y":95,"w":210,"h":72,"text":"Station readings","fill":"#E4F4F0"},
    {"id":"series","kind":"rect","x":475,"y":95,"w":210,"h":72,"text":"Hourly series"},
    {"id":"link","kind":"line","from":"station","to":"series","arrow":true}
  ]
}
```

每个对象需要唯一字符串 `id` 和 `kind`。矩形类对象均用 `x`、`y`、`w`、`h` 定位。可选的 `defaults` 提供公共样式，每个对象可以覆盖 `fill`、`stroke`、`strokeWidth`、`textColor`、`fontFamily`、`fontSize`、`bold`、`italic`、`align`。颜色写作 `#RRGGBB`，背景和文字需要实色，填充与描边也可用 `none`。`align` 接收 `left`、`center` 或 `right`。显式换行用 `\n`。

| `kind` | 必要内容及含义 |
|---|---|
| `rect`、`roundRect`、`ellipse`、`diamond`、`text` | 可直接设置 `text`。嵌在形状里的标签随节点移动，单独的 `text` 有自己的文字框。 |
| `line` | `from`、`to` 绑定对象 ID，`fromSide`、`toSide` 选 `left`、`right`、`top`、`bottom`。自由端使用 `x1,y1` 或 `x2,y2`。`via:[[x,y],…]` 指定折点，`control:[x,y]` 指定二次贝塞尔曲线的控制点，使用画布绝对坐标，二选一。省略端口时面向相邻折点、控制点或另一端。`arrow:true` 在终点画箭头，`dashed:true` 使用虚线。 |
| `polyline` | `points` 为至少两个 `[x,y]`。`closed:true` 需要至少三点并使用 `fill` 填充。开放折线支持 `arrow:true`，描边支持 `dashed:true`。 |
| `table` | `rows` 为等宽的二维字符串数组。PPTX 使用原生表格，draw.io 单元格在可移动的同一分组里。 |
| `chart` | `labels`、`values` 等长，绘制一个非负数值系列的纵向柱状图。`text` 可设标题。PPTX 含原生图表和嵌入的 Excel 数据，draw.io 中可分别编辑柱形、数值和类别。 |
| `image` | `src` 为本地 PNG 或 JPEG 路径，按 `w`、`h` 放置，应保留原图比例。如果有标注，另建文字对象。 |

给 `text` 或形状标签添加上下标时，用 `runs` 按顺序写出单行文字。`script` 可取 `sub`（下标）或 `super`（上标），各段的 `italic` 可以覆盖对象的斜体设置。`text` 可省略，同时提供时应与各段拼接的文字一致。下面的损失函数在 draw.io 和 PPTX 中各保留为一个可编辑标签。导出 PDF 时要选择本机包含 `ℒ` 等所用符号的字体，此示例使用 STIX Two Text。

```json
{"id":"loss","kind":"text","x":20,"y":10,"w":100,"h":36,"fontFamily":"STIX Two Text",
 "runs":[{"text":"ℒ","italic":true},{"text":"rec","script":"sub"}]}
```

场景文件里的图片路径相对于该 JSON 文件。MCP 内联 `scene` 的图片路径相对于 `output` 的父目录。文字、形状或连接故意越界时仍可导出，对象 ID 会出现在返回的 `outside_canvas` 中。

draw.io 中，通过 `from`、`to` 绑定的直线、折线和曲线都会跟随节点。PPTX 的直线使用原生连接线，带 `via` 或 `control` 的路径导出为可编辑的自由曲线以保留折点与弧度。在幻灯片内移动节点后，需要同步调整这些自由曲线的端点。
