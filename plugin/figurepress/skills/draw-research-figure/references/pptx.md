# 修改已有的 PowerPoint 文件

用 `inspect_pptx` 读取已有的 `.pptx`。先查看目标页，结合形状名称、文字和位置选出 ID。ID 是当前页的原生编号字符串，其他页可以出现相同编号。用 `edit_pptx` 一次提交一页或多页的改动。默认另存副本，用户明确要求覆盖时才让输入输出同路径。

## 读取

```json
{"source":"/work/method.pptx","slide":2,"ids":["4","7"]}
```

- `slide` 按演示文稿中的显示顺序从 1 开始，默认第 1 页。省略 `ids` 返回整页。结果含 `slide_count`、页面尺寸和 `shapes`。
- 每项有 `id`、`name`、`kind`、`parent`、`geometry`、`style`。文本还可有 `label` 和 `runs`，表格有 `rows`。连接线的 `source` 和 `target` 是相连形状的 ID，对应的 `sourceSite` 和 `targetSite` 是原生连接点编号。
- 位置、尺寸、字号和线宽以 96 dpi 像素表示。组内对象使用父组局部坐标。仅返回直接设置的样式，文本样式取首个文字片段，主题色显示为 `theme:名称`。母版继承的位置和样式可能没有值。

## 批量编辑

```json
{
  "source":"/work/method.pptx",
  "output":"/work/method-revised.pptx",
  "slide":2,
  "changes":[
    {"id":"4","x":68,"style":{"fill":"#D0F3ED","fontFamily":"Times New Roman"}},
    {"id":"7","style":{"stroke":"#627083","strokeWidth":2.5}},
    {"id":"9","runs":[{"text":"P","italic":true},{"text":"base","script":"sub"}]},
    {"id":"12","cells":[{"row":1,"column":2,"label":"Score","style":{"bold":true}}]}
  ]
}
```

- `x`、`y`、`w`、`h` 设置绝对数值。右移 20 像素时，把读取的 `x` 加 20 后提交。移动整个分组用组 ID。对继承母版位置的占位符，修改位置时提供完整的四个数值。
- `label` 替换整个文本，可含换行，沿用各段开头的字体样式。单行公式用 `runs` 保留各段的 `italic` 和 `script`（`sub` 或 `super`）。只改样式时省略这两项。原生 Office 公式和自动字段不能直接用普通文本替换。
- `style` 可设 `fill`、`stroke`、`strokeWidth`、`dashed`、`arrow`、`textColor`、`fontFamily`、`fontSize`、`bold`、`italic`、`align`。颜色用 `#RRGGBB`，描边和填充可设 `none`。对齐为 `left`、`center` 或 `right`。用一次调用传入多个对象的修改即可统一字体或箭头颜色。
- 同一组内的原生直线连接器会随节点移动。用 `source` 或 `target` 绑定同组内未旋转的基本形状，设为 `null` 解除绑定。返回的 `adjusted_connectors` 列出随节点位置调整的连接线。FigurePress 导出的绑定曲线和折线保留连接信息。用 `edit_pptx` 移动或缩放节点时，插件同步更新路径。直接在 PowerPoint 中拖动时，自由曲线仍需手动调整。对于缺少绑定信息的旧文件，可在请求顶层设置 `infer_routes:true`（CLI 使用 `--infer-routes`），只恢复与同组唯一边中点吻合的开放曲线或折线端点。
- 表格 `cells` 的行列从 1 开始。支持 `label`、`runs`、文字样式及背景色。合并区域访问左上角单元格。表格整体可设置文字样式。图表和图片可移动、缩放，保留嵌入数据。SmartArt、动画及任意外部工作簿不在编辑范围内。
- 每条改动可指定 `slide` 覆盖顶层页码。一批改动只保存一次文件，任一项失败时不替换目标。在副本上用 `inspect_pptx` 加 `ids` 复查改动。

## 命令行

```sh
python3 plugin/figurepress/cli.py inspect-pptx examples/rainfall.pptx --slide 1 --ids 4 7
printf '%s\n' '[{"id":"4","x":68},{"id":"7","style":{"stroke":"#627083"}}]' > changes.json
python3 plugin/figurepress/cli.py edit-pptx examples/rainfall.pptx --slide 1 --changes changes.json --output out/edited.pptx
```

## 编辑绑定数据

检查对象的 `binding`。例如对已绑定的图表执行 `{"id":"13","data":[{"index":1,"label":"A","value":8.8}]}`，将第一项数值改为 8.8。可单独给 `label` 或 `value`。带表头的表格中，数据项 1 对应表格第 2 行。直接修改 `cells` 或绑定文字的 `label` 也会触发同步。数据字段使用纯文本或数值。

插件按当前幻灯片和数据集名称同步表格、标签、图表缓存及嵌入的 Excel 工作表。图表需保留 FigurePress 生成的单系列和工作表布局。同一批修改对同一数据项给出不同值时，整批取消。用 `validate_figure` 的 `dataset_mismatch` 检查外部编辑后的差异。

带 `route:"orthogonal"` 的自动路径在端点或附近障碍物移动后会重新绕行。通过插件移动节点时，手动折线和曲线保留原有的端点跟随方式。

## 检查和恢复链接

`inspect_pptx` 的图表对象可返回 `data.labels`、`data.values` 和 `data.workbook`。当前支持单系列柱状图和原始 Data 表 A、B 两列从第 2 行起的普通数据。数值以原文返回。多系列、外部工作簿、公式单元格和其他范围需要单独核对。

外部另存导致绑定丢失时，先读出各对象并确认来源。下面的改动将有三条数据的表和图重新关联，同时指定第一项的正确值。图表只剩完整缓存时会据此重新创建内嵌工作簿。已经不在缓存里的内容无法恢复。

```json
[
  {"id":"12","bind":{"dataset":"weekly","role":"table","count":3}},
  {"id":"13","bind":{"dataset":"weekly","role":"chart","count":3},"data":[{"index":1,"value":8.8}]}
]
```

`count` 不含表头。单个文本对象用 `role:"value"` 或 `role:"label"` 并传 `index`。完成后用 `validate_figure` 核对 `data_status`。
