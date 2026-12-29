---
name: draw-research-figure
description: 用 FigurePress 把研究流程、论文方法或参考图画成可编辑的 draw.io、PowerPoint/WPS 和 SVG 文件，可导出矢量 PDF 与 PNG。支持科研主图设计、分层布局、目标栏宽检查、局部预览及按对象修改已有 .pptx 或 .drawio 文件。
---

# 绘制可编辑科研图

按用户指定的格式交付。工具使用工作区内的绝对路径。生成工具的 `output` 是文件名前缀，原生编辑和预览工具的输出路径含扩展名。区分新设计、复刻和局部编辑，沿用用户已有的手工调整、术语和风格。

## 新设计

先明确读者要看懂什么，把最清楚的位置留给关键证据。用实物路径、具体算例或共用坐标呈现差异。区分实测、模拟、假设和示意，保留单位、不确定性和边界条件。

优先看用户指定的参考。设计新主图时，可用[设计索引](references/design.md)或 [search_references](references/galleries.md) 的 `inline_preview:true` 初选。打开最相关的论文，优先读顶会正式版的完整原图、图注和相关正文。借鉴主次、对齐和配色，事实与数据取自当前材料。只看到缩略图或笔记时，交付时说明。

同一对象保持位置或色义，变化用轮廓、线型或相邻标注指出。默认用 `"theme":"paper"`。同级类别较多时可用 `list_palettes`。见[视觉与配色](references/visual.md)。

## 根据参考图或研究材料建立场景

- 复刻时先看原图，核对文字、数字、箭头方向、层次和版面，保留原有含义和配色。仅裁取必需的照片或纹理作为 `image`。无法辨读的数据留待核对。支持的本地 SVG 可直接用 `render_svg_reference`，传入 `source`、`output`、`formats`。遇到不支持的元素时，查看原图并重建相关结构。见 [SVG 导入范围](references/svg.md)。
- 一张图写成一个场景，按绘制顺序分配稳定 ID。画幅自由时可同时省略 `width` 和 `height`，让画布随内容定尺寸。独立模块用 `group` 并设 `native:true`，方便整组移动。用 `role` 标记无字分区框 `panel`、无字分叉点 `junction`、旁注 `annotation` 和重点 `accent`。分区标题单独标注。带 + 或 × 的运算节点照常用 `from`、`to` 连接。形状与连线可设 `dashed:true`。
- 规则结构可用 `pipeline`、`graph`、`matrix`、`distribution`、`repeat`、`neuralNetwork`、`featureMap` 或 `attention`。同级模块用 `group` 的 `layout:"row"` 或 `layout:"column"` 排列，`gap` 控制留白。`pipeline` 和 `graph` 可用 `fit:true` 给长标签留足空间。无环分支用 `layout:"layered"`，反馈单独画 `line`。器件内部的连接点可用[分组内端口](references/scene.md#器件与端口)。用 `from`、`to` 绑定节点，折点用 `via`，曲线用 `control`。
- 需要看到对象形状时用 `path` 勾出轮廓，用 `line.label` 标出传递的量或成立条件。长标签在指定宽度内用 `wrap:true`。有实际序列时用 `linePlot` 共用坐标轴，注明单位和区间含义。等距类别和数值横轴要分清，间距有意义时传 `xValues`。
- 公式用 `runs` 保持斜体和上下标在同一标签内。共享数据放入 `datasets`，用 `dataset` 绑定表格、柱状图和文字。详见[场景格式](references/scene.md)。
- `render_figure` 只传 `scene` 和 `scene_path` 中的一项。用一次调用生成所需 `formats`，例如 `["drawio","pptx","svg"]`。已知最终栏宽时一并传 `target_width_mm`。把作者明确要求保留的原文放入 `required_text`，例如门控条件。容易放错的数值用 `expected_labels` 按对象 ID 对照原始材料。只在需要交付或保存位图时额外选 `png`。

## 编辑已有文件

- 场景 JSON 用 `edit_scene` 按 ID 传入局部改动，例如 `[{"id":"encoder","dx":20}]`。一次保存修订版 JSON 和指定格式。旧场景自动迁移到当前 `schemaVersion`。见[增量编辑](references/scene.md)。
- 手工改过原生文件时优先直接编辑它，通常另存副本。用 `inspect_pptx` 读取目标页（`slide` 从 1 开始），再用 `edit_pptx` 按页和原生 ID 批量修改文字、公式、位置、配色、表格或直线连接。见[编辑 PowerPoint](references/pptx.md)。
- 用 `inspect_drawio` 读取指定 `page`，保留公式的 `runs`，先看连线 `geometry` 再调端点和路径。合并为一次 `edit_drawio` 调用。见[编辑 draw.io](references/drawio.md)。
- 用 `ids`、`query`、`fields` 或 `compact:true` 缩小读取范围。带 `binding` 的数据只改一处并核对同页引用。仅在已知关联对象、行数和来源时用 `bind` 恢复绑定。`data_status` 为 `unverifiable` 时说明无法核实。移动后用 `adjusted_connectors` 定位改道连线。
- 用 `import_figure` 导入原生页面，`all_pages:true` 逐页输出。根据 `issues` 对照原图核对端点、组内文字与公式。导入有缺失时说明并优先编辑原件。用 `inspect_changes` 对照原场景后用 `sync_scene` 回写。并行修改时保留共同基础 JSON，用 `merge_scene` 三方合并并处理按 ID、字段和基础值列出的冲突。

## 交付前看一遍图

优先看 `render_figure` 返回的场景预览和 `review`、`outside_canvas`。没有内嵌图时打开 PNG 或用 `render_preview`。核对原生换行或连线时，预览实际保存的 `.drawio` 或 `.pptx`。小字可用 `ids` 或 `region` 放大，检查灰度可用 `grayscale:true`。

对照材料核对关键差异、箭头方向、数值归属和条件边界。局部错误直接修，主次不清时再调整构图，保留数据绑定和对象 ID。按需用 `validate_figure` 检查交付尺寸或用 `preview_diff` 查看改动。见[查找与检查](references/review.md)。

交付文件路径，注明预览来源和待核对内容。未看到图像时说明尚未做视觉检查。

## PDF 与环境

场景或支持的 SVG 在 `formats` 中加入 `pdf`。遇到 `missing_glyphs` 时改用覆盖相应字形的本地字体。已手动修改过的文档用 `export_document_pdf` 按打印布局导出所有页，输入输出均含扩展名。

`figurepress_bootstrap` 或命令行 `bootstrap` 查看可选依赖，只有明确传入 `--install` 才安装。用 `figurepress_status` 查看当前 MCP 进程、版本及渲染能力。若本地诊断正常但会话报 `Transport closed` 或工具列表过旧，重新连接插件或重启客户端。
