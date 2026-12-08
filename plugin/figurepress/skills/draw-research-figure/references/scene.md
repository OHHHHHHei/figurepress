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

每个对象需要唯一字符串 `id` 和 `kind`。矩形类对象均用 `x`、`y`、`w`、`h` 定位。可选的 `defaults` 提供公共样式，每个对象可以覆盖 `fill`、`stroke`、`strokeWidth`、`textColor`、`fontFamily`、`fontSize`、`bold`、`align`。颜色写作 `#RRGGBB`，背景和文字需要实色，填充与描边也可用 `none`。`align` 接收 `left`、`center` 或 `right`。显式换行用 `\n`。

| `kind` | 必要内容及含义 |
|---|---|
| `rect`、`roundRect`、`ellipse`、`diamond`、`text` | 可直接设置 `text`。嵌在形状里的标签随节点移动，单独的 `text` 有自己的文字框。 |
| `line` | 用 `from`、`to` 指定两端的对象 ID，可向后引用。`fromSide`、`toSide` 支持 `left`、`right`、`top`、`bottom`，省略时按另一端的方向选取。自由端用 `x1,y1` 或 `x2,y2` 指定，可与绑定端混用。`arrow:true` 在终点添加箭头。 |
| `polyline` | `points` 为至少两个 `[x,y]`。`closed:true` 需要至少三点并使用 `fill` 填充。开放折线支持 `arrow:true`。 |
| `table` | `rows` 为等宽的二维字符串数组。PPTX 使用原生表格，draw.io 单元格在可移动的同一分组里。 |
| `chart` | `labels`、`values` 等长，绘制一个非负数值系列的纵向柱状图。`text` 可设标题。PPTX 含原生图表和嵌入的 Excel 数据，draw.io 中可分别编辑柱形、数值和类别。 |
| `image` | `src` 为本地 PNG 或 JPEG 路径，按 `w`、`h` 放置，应保留原图比例。如果有标注，另建文字对象。 |

场景文件里的图片路径相对于该 JSON 文件。MCP 内联 `scene` 的图片路径相对于 `output` 的父目录。文字、形状或连接故意越界时仍可导出，对象 ID 会出现在返回的 `outside_canvas` 中。
