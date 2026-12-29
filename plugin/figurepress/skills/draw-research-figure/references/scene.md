# 场景格式

`width`、`height`、坐标、线宽以及字号都用 96 dpi 的像素。原点在左上角，`items` 从后往前叠放。PPTX 的宽和高各支持 96 到 5376 像素。一个场景对应一张图、一页幻灯片。

```json
{
  "theme": "paper",
  "width": 760, "height": 280, "background": "#FFFFFF",
  "defaults": {"fontFamily": "Arial", "fontSize": 18},
  "items": [
    {"id":"x","kind":"ellipse","x":40,"y":98,"w":52,"h":52,"text":"x","italic":true},
    {"id":"f","kind":"rect","x":244,"y":100,"w":125,"h":48,"text":"F(x)"},
    {"id":"add","kind":"ellipse","x":528,"y":101,"w":46,"h":46,"text":"+","fontSize":26},
    {"id":"y","kind":"text","x":623,"y":103,"w":125,"h":42,"text":"F(x) + x"},
    {"id":"input","kind":"line","from":"x","to":"f","arrow":true},
    {"id":"main","kind":"line","from":"f","to":"add","arrow":true},
    {"id":"skip","kind":"line","role":"accent","from":"x","to":"add","via":[[66,206],[551,206]],"stroke":"#984126","arrow":true},
    {"id":"result","kind":"line","from":"add","to":"y","arrow":true}
  ]
}
```

每个对象需要唯一字符串 `id` 和 `kind`。矩形类对象均用 `x`、`y`、`w`、`h` 定位。可选的 `defaults` 提供公共样式，每个对象可以覆盖 `fill`、`stroke`、`strokeWidth`、`textColor`、`fontFamily`、`fontSize`、`bold`、`italic`、`align`。颜色可写作 `#RRGGBB` 或引用[色板](visual.md)中的色位，背景和文字需要实色，填充与描边也可用 `none`。`align` 接收 `left`、`center` 或 `right`。显式换行用 `\n`。

同时省略 `width` 和 `height` 时启用自适应画布，默认采用 `paper`。最外层组合或流程未指定位置时从 `(24, 24)` 开始。画布向右和向下留出 24 像素，宽高均至少为 96 像素。原点不移动。需要固定画幅时同时给出宽和高。

新图优先使用顶层 `"theme":"paper"`。该主题采用深灰线条、白底节点和直角流程框，重点由作者指定。指定画幅且省略 `theme`，或显式选 `"classic"` 时保留 v0.9.1 的配色和圆角默认值，避免旧图回写出现样式漂移。指定的单个图元样式优先。

可选顶层 `palette` 仅解析显式色位。例如设 `"palette":"focus"` 后，可将上面旁路的描边改为 `"stroke":"$accent"`。`defaults`、子项、连线以及 `overrides` 使用同一色板。图库色板用 `list_palettes` 返回的 ID，按顺序引用 `$a`、`$b` 等。例如 `"palette":"set-004"` 支持 `"fills":["$a","$b","$c"]`。`mono`、`focus`、`paired`、`categorical`、`sequential` 和 `diverging` 的色位与使用条件见[视觉与配色](visual.md)。

## 分组和图元角色

每个需要独立移动的模块用一个 `group` 并设 `native:true`。例如把两套各有三行的矩阵分别编组，间距检查就会按各自的行列计算。跨组连线放在组外，使用带组前缀的完整 ID。分组按内容组织，无需给每组画外框。

普通图元可设置一项 `role`，在 draw.io 与 PPTX 中随图元保存。角色不改变颜色或形状，也不改变数据绑定中的 `binding.role`。

| 角色 | 用法 |
|---|---|
| `panel` | 分区用的 `rect` 或 `roundRect`。需要弱分界时可用 `"fill":"none","dashed":true`。自动吸附跳过无字分区框。 |
| `junction` | 标记连线交点用的椭圆、矩形、圆角矩形或菱形。可照常绑定到该点。 |
| `annotation` | 解释文字或旁注，不与流程节点一起比较间距。 |
| `accent` | 要读者优先注意的变化，例如一条反馈边。仍需指定实际颜色、线型等样式。 |

无文字的 `panel` 和 `junction` 可与路径、节点相交，布线不会为它们绕行。标题另放 `annotation`，其文字仍检查遮挡。用角色表达真实用途，避免为了消除提示给普通节点标记分区角色。

### 器件与端口

让光束接到分光镜中心时，把外壳、镀膜线和透明端口编在一个原生组里。外部连线绑定端口完整 ID。外壳用无字 `panel`，标签另放，保留遮挡检查。下面是可独立渲染的局部场景。

```json
{
  "theme":"paper","width":220,"height":150,"items":[
    {"kind":"group","id":"split","native":true,"x":80,"y":66,"items":[
      {"kind":"rect","id":"shell","role":"panel","x":0,"y":0,"w":48,"h":48,"fill":"#EBF2F5"},
      {"kind":"path","id":"coating","d":"M0 48 L48 0"},
      {"kind":"ellipse","id":"port","role":"junction","x":23,"y":23,"w":2,"h":2,"fill":"none","stroke":"none"}
    ]},
    {"kind":"line","id":"in","x1":12,"y1":90,"to":"split-port","toSide":"left"},
    {"kind":"line","id":"up","from":"split-port","fromSide":"top","x2":104,"y2":14,"arrow":true},
    {"kind":"line","id":"out","from":"split-port","fromSide":"right","x2":208,"y2":90,"arrow":true}
  ]
}
```

光路沿实际入射与出射方向画。移动器件后复核角度、端口和镜面朝向。原生文件中保留端口及其分组。连线跟随只保证端点连接。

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

## 折线、区间带和图例

`linePlot` 用一套线性坐标画所有系列。图例、轴、曲线和区间带组成可编辑分组，默认大小 480 × 280。系列用 `name` 命名，`values` 可以有负数，也可以换成指向共享数据的 `dataset`。所有系列至少含两个样本且数量相同。共享数据沿用非负约束，各系列标签须同序一致。

```json
{"kind":"linePlot","id":"trend","xValues":[0,1,4],"yDomain":[0,10],"xLabel":"Time (s)","yLabel":"Amplitude (V)",
 "series":[
   {"name":"Observed","values":[2,5,7],"lower":[1,4,5],"upper":[3,7,8],"bandFill":"#DEECF3","stroke":"#215F8A"},
   {"name":"Reference","values":[2,3,4],"dashed":true,"stroke":"#A54D18"}
 ]}
```

`xValues` 为严格递增的数值。省略时等距排列，横轴标注为数据集标签或从 1 开始的序号。刻度拥挤时会减少标签，保留全部数据点。纵轴自动覆盖全部值，手动给出的 `yDomain` 也须覆盖区间。仅在有上下界时提供成对的 `lower`、`upper`，并在图上说明区间定义。每个值须落在对应区间内。多个色带为实色，重叠时可分图并固定相同坐标范围。

默认图例沿用各系列的 `stroke`、`strokeWidth` 和 `dashed`。多图共用时设置 `legend:false`，单独放置 `{"kind":"legend","id":"key","entries":[{"name":"Observed","stroke":"#215F8A"},{"name":"Reference","dashed":true,"stroke":"#A54D18"}]}`。

用 `edit_scene` 的 `changes:[{"dataset":"weekly","data":[{"index":2,"value":6}]}]` 更新源数据并重新绘图。区间和派生序列由作者提供，修改时一起复核。修改曲线或图例的颜色、粗细和虚实时两者保持一致。为避免下一次数值修订仍显示旧坐标，系列折点、色带、轴和刻度只从数据生成。单位写在 `xLabel` 或 `yLabel`。导出后，曲线为分组矢量对象。直接移动原生文件里的点不会反推数据，也没有内嵌的折线图工作簿。保留原始场景 JSON 做数据修订。`import_figure` 从原生文件读回的曲线只有坐标和 `plotDataset` 标记，没有完整的坐标轴和区间定义。导入后的标记也会保留，防止单独更新与折线共用的数据。用 `edit_drawio` 或 `edit_pptx` 修改折线共用的数据时，插件会提示从原始场景重绘。`sync_scene` 可以写回自由摆放的整组平移。自动布局中的位置和重复副本请回到源场景调整。

## 按内容排列模块

`group` 设置 `layout:"row"` 横排或 `layout:"column"` 纵排。每个子项占一个位置，包括嵌套的组、矩阵和流程。按实际外框排列，保留模块内的相对位置。组内绑定端点的连线跟随节点，不占位置。`gap` 是非负间隔，默认 24。`align` 在垂直于排列方向的一轴上对齐，可用 `start`、`center`（默认）或 `end`。文字和带标签的形状可省略坐标与尺寸。

```json
{
  "items": [
    {"kind":"group","id":"detail","layout":"column","gap":12,"items":[
      {"kind":"text","id":"label","text":"Query and reference","bold":true},
      {"kind":"group","id":"pair","layout":"row","items":[
        {"kind":"matrix","id":"q","rows":3,"columns":3},
        {"kind":"matrix","id":"r","rows":3,"columns":5}
      ]}
    ]}
  ]
}
```

只需平移一组手工布置好的对象时，省略组上的 `layout`。手工指定的尺寸覆盖和位移仍以原值为准，检查预览确认是否留有足够空间。

修改标签、绑定值或尺寸时，开启自适应的模块会重新排列，后续节点可能随之移动。同一批修改里，插件先完成重排，再应用子节点的绝对坐标或相对位移。回写时，手动移动过的坐标按原生文件保留。不同机器的可用字体和测量工具可能影响文字宽度。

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
- `direction` 为 `horizontal`（默认）或 `vertical`。按节点实际尺寸居中对齐，`gap` 默认 32。父项的 `shape`、`w`、`h` 指定节点形状和尺寸，流程节点默认 120 × 40，形状随主题变化，图默认 40 × 40 椭圆。设 `"fit": true` 时，会在 `linear` 或 `layered` 排版前按标签（含 `defaults` 与节点字体、中文、`\n` 换行及 `runs`）自动增大节点尺寸，显式或默认 `w`、`h` 作为最小值。更新标签或绑定值时重新测量。省略 `fit` 保持原有固定尺寸。`edgeStyle` 可设 `stroke`、`strokeWidth`、`dashed`、`arrow`。
- `matrix` 的 `w`、`h` 是单格尺寸，默认 16 × 16。`rows` 默认 1，`columns` 必填。`gapX`、`gapY` 默认 0。单格 ID 如 `m-1-2`（第一行第二列）。
- `distribution` 按非负数值的比例画无标签柱条，最高柱占满指定高度，零值保留空位。`w`、`h` 是总尺寸，`gap` 默认 4。柱条 ID 如 `d-bar-2`。矩阵与分布图均可传单色或每列一色的 `fills`。
- `group` 把 `items` 的局部坐标平移到 `x,y`。`repeat` 再按 `count` 复制，`dx,dy` 是每次偏移。组内的 ID 和引用自动加前缀，如 `groupId-p-1` 或 `repeatId-2-p-1`。组内连线使用局部 ID，跨组连线在组外用完整 ID。两者默认展开为独立图元。设置 `native:true` 时，PPTX 和 draw.io 保留原生分组，支持嵌套和整组移动。
- 场景顶层可设 `"snap": 2`。自由线端在 2 像素内仅匹配一个矩形、圆角矩形、椭圆或菱形的边中点时，自动绑定它。默认关闭。已有 ID 绑定优先。

## 分支、汇合和科研组件

`graph` 默认沿一条轴排布。对有向无环图使用 `layout:"layered"`，按依赖关系分层，同层按输入顺序排列。`gap` 控制层间距，`siblingGap` 控制层内间距。支持 `direction:"vertical"`。普通 `line` 可用 `route:"orthogonal"` 绕开其他节点的矩形范围。自动路径尽量避开已有线段并分配连接点。相同 `bus` 名的连线允许共用线段。`fromOffset`、`toOffset` 可指定连接点在边上的比例，范围为 0 到 1 之间，默认中点，分支可自动分配。分层图默认自动布线，给定 `via` 或 `control` 的边沿用手动路径。使用插件移动端点或障碍物后，受影响的自动路线会重新计算，手工指定的路径保留手工布线方式。循环反馈可用普通布局和显式路径。

```json
{"kind":"graph","id":"branch","layout":"layered","x":30,"y":25,"w":100,"h":40,
 "shape":"rect","nodes":["Input","Local","Global","Fusion"],"edges":[[1,2],[1,3],[2,4],[3,4]]}
```

下面的组件展开为带可预测 ID 的原生图元。放入带 `native:true` 的 `group` 可以整体移动。

- `neuralNetwork` 的 `layers:[3,4,2]` 生成全连接层，`w,h` 指定节点大小。节点 ID 如 `net-2-4`。`gap`、`siblingGap` 和 `edgeStyle` 可调。
- `featureMap` 的 `count` 指定平面数，`dx,dy` 指定偏移，`w,h` 指定每个平面大小，`text` 标记最前面的平面。平面 ID 从 `map-1` 开始。
- `attention` 生成缩放点积注意力示意图，包含 Q、K、V、分数、缩放、Softmax 和输出节点。支持 `w,h,gap,siblingGap,direction,edgeStyle,shape`。默认形状与流程节点一致，可指定 `"shape":"roundRect"`。ID 后缀分别为 `q,k,v,scores,scale,softmax,output`。

## 普通对象

| `kind` | 必要内容及含义 |
|---|---|
| `rect`、`roundRect`、`ellipse`、`diamond`、`text` | 可直接设置 `text`。嵌在形状里的标签随节点移动，单独的 `text` 有自己的文字框。四种形状都支持 `dashed:true` 虚线边框。 |
| `line` | `from`、`to` 绑定对象 ID，`fromSide`、`toSide` 选 `left`、`right`、`top`、`bottom`。自由端使用 `x1,y1` 或 `x2,y2`。`via:[[x,y],…]` 指定折点，`control:[x,y]` 指定二次贝塞尔曲线的控制点，使用画布绝对坐标，二选一。省略端口时面向相邻折点、控制点或另一端。`arrow:true` 在终点画箭头，`dashed:true` 使用虚线。 |
| `path` | `d` 使用 SVG 绝对指令 M、L、Q、C、Z，可混合直线、二次和三次曲线。填色时每个子路径用 Z 闭合。例子为 `"d":"M10 40 C35 0 65 0 90 40 Q50 80 10 40 Z"`。支持 `dashed`。 |
| `polyline` | `points` 为至少两个 `[x,y]`。`closed:true` 需要至少三点并使用 `fill` 填充。开放折线支持 `arrow:true`，描边支持 `dashed:true`。 |
| `table` | `rows` 为等宽的二维字符串数组。PPTX 使用原生表格，draw.io 单元格在可移动的同一分组里。 |
| `chart` | `labels`、`values` 等长，绘制一个非负数值系列的纵向柱状图。`text` 可设标题。PPTX 含原生图表和嵌入的 Excel 数据，draw.io 中可分别编辑柱形、数值和类别。 |
| `image` | `src` 为本地 PNG 或 JPEG 路径，按 `w`、`h` 放置，应保留原图比例。如果有标注，另建文字对象。 |

给 `roundRect` 设置 `radius` 可指定像素圆角，范围为 0 至短边的一半。普通文字和节点标签可设 `wrap:true` 指定按宽度断行，保留显式换行。为独立文字框留足高度。流程节点会随行数增高。公式 `runs` 保持单行。

`line` 可加 `"label":"T ≤ 2"`，可选 `labelPosition` 为 0 至 1 的位置，默认居中。折线按路程定位，二次曲线按参数定位。`labelOffset:[dx,dy]` 指定标注中心相对于线上位置的偏移，省略时自动避开线条。标注在场景重新布线后定位，导出为 ID 添加 `-label` 后缀的独立文字框。原生编辑器里拖动连线时需单独调整标注。

给 `text` 或形状标签添加上下标时，用 `runs` 按顺序写出单行文字。`script` 可取 `sub`（下标）或 `super`（上标），各段的 `italic` 可以覆盖对象的斜体设置。`text` 可省略，同时提供时应与各段拼接的文字一致。下面的损失函数在 draw.io 和 PPTX 中各保留为一个可编辑标签。场景 PDF 按字符尝试本机可用的备用字体，`missing_glyphs` 列出仍缺失的字符，此示例使用 STIX Two Text。

```json
{"id":"loss","kind":"text","x":20,"y":10,"w":100,"h":36,"fontFamily":"STIX Two Text",
 "runs":[{"text":"ℒ","italic":true},{"text":"rec","script":"sub"}]}
```

输出文件与图中引用的素材重名时，会在写入前提示更换前缀。场景文件里的图片路径相对于该 JSON 文件。MCP 内联 `scene` 的图片路径相对于 `output` 的父目录。文字、形状或连接故意越界时仍可导出，对象 ID 会出现在返回的 `outside_canvas` 中。

draw.io 中，通过 `from`、`to` 绑定的直线、折线和曲线都会跟随节点。PPTX 的普通直线使用原生连接线，带 `route`、`via` 或 `control` 的路径导出为可编辑的自由曲线以保留折点与弧度。使用 `edit_pptx` 移动绑定节点时会调整自由曲线端点，直接在 PowerPoint 界面拖动时需手动调整。
