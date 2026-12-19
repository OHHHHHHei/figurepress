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

## 增量编辑场景

`edit_scene` 读取 `source`，保存 `output.json` 和所选格式。`output` 为文件名前缀，使用新前缀可保留原稿。所有输出以本次修改后的 JSON 为准，原生文件中的额外手工改动不会回写到场景。

```json
{
  "source":"/work/rainfall.json",
  "output":"/work/revised",
  "changes":[
    {"id":"station","dx":20,"fill":"#DAF2ED"},
    {"id":"measurements","data":[{"index":1,"value":8.8}]}
  ],
  "formats":["drawio","pptx","svg","pdf"]
}
```

按 ID 更新原字段，`null` 可移除可选字段。`x` 和 `y` 是绝对位置，`dx` 和 `dy` 是相对移动量。`repeat` 容器上的 `dx`、`dy` 保留原有重复间距含义。展开后的图元使用完整 ID，改动记在 `overrides` 中，保留原来的布局结构。对绑定对象用 `data` 修改共享数据。CLI 用 `edit-scene` 和 `--changes changes.json`，改动文件只含数组。

## 同一组数据画表格、柱状图和标签

`datasets` 按名称保存等长的类别和非负数值数组。表格用 `headers` 设置两列表头，图表用 `text` 设置标题，文字标签用从 1 开始的 `index` 选定数据行，`field` 取 `value`（默认）或 `label`。同一个对象使用 `dataset` 时省略手写的行、数据或标签内容。

```json
{
  "width": 600, "height": 300,
  "datasets": {"weekly":{"labels":["A","B"],"values":[6.2,9.1]}},
  "items": [
    {"id":"readings","kind":"table","dataset":"weekly","headers":["Station","mm"],"x":15,"y":20,"w":220,"h":150},
    {"id":"totals","kind":"chart","dataset":"weekly","x":260,"y":15,"w":300,"h":240},
    {"id":"first","kind":"text","dataset":"weekly","index":1,"x":15,"y":200,"w":100,"h":40}
  ]
}
```

通过插件编辑 PPTX 或 draw.io 时，`binding` 标明对象的数据来源。修改一个表格数据单元格、绑定的文字或图表数据后，同页引用随之更新。旧文件没有绑定时仍独立编辑。不同文件、不同页和原始 JSON 分别保存。SVG、PNG 和 PDF 只呈现导出时的内容。

## 简写和自动排版

同一场景可以混用简写与普通对象。简写在导出前展开，每个图元都能独立编辑。以下四项可放入 760 × 280 的场景。

```json
[
  {"kind":"pipeline","id":"p","x":20,"y":20,"gap":40,"nodes":["Input","Encoder","Output"]},
  {"kind":"matrix","id":"m","x":30,"y":120,"rows":3,"columns":4,"gapY":3,"fills":["#EAF1F5","#D4E3EB","#B7D0DF","#8FAABC"]},
  {"kind":"graph","id":"g","x":180,"y":120,"nodes":["A","B","C"],"edges":[[1,2],[2,3],{"from":1,"to":3,"control":[272,225]}]},
  {"kind":"distribution","id":"d","x":460,"y":120,"w":80,"h":50,"values":[2,5,1]}
]
```

- `pipeline` 按顺序连线。`graph` 用 `edges` 指定连接，两端可以是从 1 起的序号或节点 ID。`nodes` 接收文字或含 `id`、`kind`、`runs`、尺寸、坐标或样式的对象。节点默认 ID 为 `p-1` 等，箭头为 `p-edge-1` 等。可以从外部绑定这些 ID。
- `direction` 为 `horizontal`（默认）或 `vertical`。按节点实际尺寸居中对齐，`gap` 默认 32。父项的 `shape`、`w`、`h` 指定节点形状和尺寸，流程默认 120 × 40 圆角矩形，图默认 40 × 40 椭圆。`edgeStyle` 可设 `stroke`、`strokeWidth`、`dashed`、`arrow`。
- `matrix` 的 `w`、`h` 是单格尺寸，默认 16 × 16。`rows` 默认 1，`columns` 必填。`gapX`、`gapY` 默认 0。单格 ID 如 `m-1-2`（第一行第二列）。
- `distribution` 按非负数值的比例画无标签柱条，最高柱占满指定高度，零值保留空位。`w`、`h` 是总尺寸，`gap` 默认 4。柱条 ID 如 `d-bar-2`。矩阵与分布图均可传单色或每列一色的 `fills`。
- `group` 把 `items` 的局部坐标平移到 `x,y`。`repeat` 再按 `count` 复制，`dx,dy` 是每次偏移。组内的 ID 和引用自动加前缀，如 `groupId-p-1` 或 `repeatId-2-p-1`。组内连线使用局部 ID，跨组连线在组外用完整 ID。两者默认展开为独立图元。设置 `native:true` 时，PPTX 和 draw.io 保留原生分组，支持嵌套和整组移动。
- 场景顶层可设 `"snap": 2`。自由线端在 2 像素内仅匹配一个矩形、圆角矩形、椭圆或菱形的边中点时，自动绑定它。默认关闭。已有 ID 绑定优先。

## 分支、汇合和科研组件

`graph` 默认沿一条轴排布。对有向无环图使用 `layout:"layered"`，按依赖关系分层，同层按输入顺序排列。`gap` 控制层间距，`siblingGap` 控制层内间距。支持 `direction:"vertical"`。普通 `line` 可用 `route:"orthogonal"` 绕开其他节点的矩形范围。自动路径尽量避开已有线段并分配连接点。相同 `bus` 名的连线允许共用线段。`fromOffset`、`toOffset` 可指定连接点在边上的比例，范围为 0 到 1 之间，默认中点，分支可自动分配。分层图默认自动布线，给定 `via` 或 `control` 的边沿用手动路径。使用插件移动端点或障碍物后，受影响的自动路线会重新计算，手工指定的路径保留手工布线方式。循环反馈可用普通布局和显式路径。

```json
{"kind":"graph","id":"branch","layout":"layered","x":30,"y":25,"w":100,"h":40,
 "shape":"roundRect","nodes":["Input","Local","Global","Fusion"],"edges":[[1,2],[1,3],[2,4],[3,4]]}
```

下面的组件展开为带可预测 ID 的原生图元。放入带 `native:true` 的 `group` 可以整体移动。

- `neuralNetwork` 的 `layers:[3,4,2]` 生成全连接层，`w,h` 指定节点大小。节点 ID 如 `net-2-4`。`gap`、`siblingGap` 和 `edgeStyle` 可调。
- `featureMap` 的 `count` 指定平面数，`dx,dy` 指定偏移，`w,h` 指定每个平面大小，`text` 标记最前面的平面。平面 ID 从 `map-1` 开始。
- `attention` 生成缩放点积注意力示意图，包含 Q、K、V、分数、缩放、Softmax 和输出节点。支持 `w,h,gap,siblingGap,direction,edgeStyle`。ID 后缀分别为 `q,k,v,scores,scale,softmax,output`。

## 普通对象

| `kind` | 必要内容及含义 |
|---|---|
| `rect`、`roundRect`、`ellipse`、`diamond`、`text` | 可直接设置 `text`。嵌在形状里的标签随节点移动，单独的 `text` 有自己的文字框。 |
| `line` | `from`、`to` 绑定对象 ID，`fromSide`、`toSide` 选 `left`、`right`、`top`、`bottom`。自由端使用 `x1,y1` 或 `x2,y2`。`via:[[x,y],…]` 指定折点，`control:[x,y]` 指定二次贝塞尔曲线的控制点，使用画布绝对坐标，二选一。省略端口时面向相邻折点、控制点或另一端。`arrow:true` 在终点画箭头，`dashed:true` 使用虚线。 |
| `polyline` | `points` 为至少两个 `[x,y]`。`closed:true` 需要至少三点并使用 `fill` 填充。开放折线支持 `arrow:true`，描边支持 `dashed:true`。 |
| `table` | `rows` 为等宽的二维字符串数组。PPTX 使用原生表格，draw.io 单元格在可移动的同一分组里。 |
| `chart` | `labels`、`values` 等长，绘制一个非负数值系列的纵向柱状图。`text` 可设标题。PPTX 含原生图表和嵌入的 Excel 数据，draw.io 中可分别编辑柱形、数值和类别。 |
| `image` | `src` 为本地 PNG 或 JPEG 路径，按 `w`、`h` 放置，应保留原图比例。如果有标注，另建文字对象。 |

给 `text` 或形状标签添加上下标时，用 `runs` 按顺序写出单行文字。`script` 可取 `sub`（下标）或 `super`（上标），各段的 `italic` 可以覆盖对象的斜体设置。`text` 可省略，同时提供时应与各段拼接的文字一致。下面的损失函数在 draw.io 和 PPTX 中各保留为一个可编辑标签。场景 PDF 按字符尝试本机可用的备用字体，`missing_glyphs` 列出仍缺失的字符，此示例使用 STIX Two Text。

```json
{"id":"loss","kind":"text","x":20,"y":10,"w":100,"h":36,"fontFamily":"STIX Two Text",
 "runs":[{"text":"ℒ","italic":true},{"text":"rec","script":"sub"}]}
```

输出文件与图中引用的素材重名时，会在写入前提示更换前缀。场景文件里的图片路径相对于该 JSON 文件。MCP 内联 `scene` 的图片路径相对于 `output` 的父目录。文字、形状或连接故意越界时仍可导出，对象 ID 会出现在返回的 `outside_canvas` 中。

draw.io 中，通过 `from`、`to` 绑定的直线、折线和曲线都会跟随节点。PPTX 的普通直线使用原生连接线，带 `route`、`via` 或 `control` 的路径导出为可编辑的自由曲线以保留折点与弧度。使用 `edit_pptx` 移动绑定节点时会调整自由曲线端点，直接在 PowerPoint 界面拖动时需手动调整。
