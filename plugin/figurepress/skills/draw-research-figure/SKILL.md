---
name: draw-research-figure
description: 用 FigurePress 把参考图或研究流程画成可编辑的 draw.io、PowerPoint/WPS 文件和 SVG，支持分层布局、科研组件、图形质量检查、局部预览及矢量 PDF，也能直接读取和按对象修改已有的 PowerPoint/WPS .pptx 幻灯片和 .drawio 文件。适合要求保留文字、形状、箭头、表格或图表的科研插图。
---

# 绘制可编辑科研图

用户指定 draw.io 时交付 `.drawio`，指定 PowerPoint 或 WPS 时交付 `.pptx`。`output` 使用工作区内的绝对路径。生成工具接收文件名前缀，编辑和预览工具接收含扩展名的路径。

- **已有场景 JSON。** 用 `edit_scene` 按 ID 传入局部改动，例如 `[{"id":"encoder","dx":20}]`。`source` 是 JSON 路径，`output` 是文件名前缀，一次保存修订版 JSON 和 `formats` 指定的图稿。改过原生文件后，优先直接编辑该文件。见[增量编辑](references/scene.md)。
- **已有 `.pptx`。** 用 `inspect_pptx` 读取目标页（`slide` 从 1 开始），已知对象 ID 时用 `ids` 限定范围。用 `edit_pptx` 按页码和原生 ID 批量修改文字、公式、位置、配色、表格单元格或直线连接关系。通常另存副本，保留手动调整过的内容。详见[编辑 PowerPoint](references/pptx.md)。
- **已有 `.drawio`。** 用 `inspect_drawio` 读取指定页，已知 ID 时传 `ids` 只取相关对象。改公式时保留 `runs`，调整连线时读取 `geometry` 里的端点和路径。把改动合并成一次 `edit_drawio` 调用，通常交付一个新的 `.drawio` 副本。多页、富文本和连接关系见[原生文件编辑](references/drawio.md)。
- **本地 SVG 参考图。** 用 `render_svg_reference` 直接读取文件，传入 `source`、`output`、`formats`。若返回某个图形或样式不受支持，查看原图，把该图按下一种方式构成场景。见[可直接导入的 SVG 元素](references/svg.md)。
- **图片、研究说明或新设计。** 先看参考图或读研究内容，辨认文字、数据、箭头方向和版面。一张图写成一个场景，使用稳定 ID 和有先后顺序的对象。分支汇合用 `graph` 的 `layout:"layered"`，原生分组用 `group` 的 `native:true`。神经网络、特征图和注意力结构可用 `neuralNetwork`、`featureMap`、`attention`。规则结构优先用 `pipeline`、`graph`、`matrix`、`distribution` 或 `repeat`，用 `group` 平移局部结构。连接两个节点时指定 `from`、`to`。折线用 `via` 指定折点，弧线用 `control` 指定控制点，虚线用 `dashed`。公式用 `runs` 在同一标签内排斜体和上下标。表格、图表和文字标签引用同一组数据时，在 `datasets` 中定义一次，用 `dataset` 绑定各对象。无法辨读的数据留待核对。照片或纹理只裁出实际需要的局部作为 `image`。用一次 `render_figure` 编译，后续修改场景可再次生成。字段与示例见[场景格式](references/scene.md)。

编辑带 `binding` 的对象时，只改一处数据并检查同页引用。对没有绑定的旧图，先核对各处数据的来源。`data_status` 为 `unverifiable` 时说明无法确认一致性。仅在明确知道关联对象、数据行数和数据来源时使用 `bind` 恢复绑定。移动节点或障碍物后，用 `adjusted_connectors` 定位重新布线的对象。

多人或多工具同时修改同一场景时，保留共同的基础 JSON，使用 `merge_scene` 合并当前 JSON 和原生文件的修改。没有冲突才会写出结果，冲突会按对象 ID、字段和基础值返回。导入整套 PPTX 或 draw.io 页面时给 `import_figure` 传 `all_pages:true`，每页会输出一个编号场景。旋转图形和 draw.io 起点箭头会转换为可编辑场景对象。无法读取的单个对象会留在 `issues` 中，同时保留其余可读取对象。

查找对象时优先用 `query`、`fields` 或 `compact:true` 减少返回内容。多页编辑可在每条改动中指定 `slide` 或 `page`，一次保存。按需用 `validate_figure` 检查文字、间距和路径，用 `render_preview` 加 `ids` 或 `region` 核对修改区域。详见[查找与检查](references/review.md)。

`render_figure` 接收内联 `scene` 或本地 `scene_path`。只传其中一项。`formats` 可按交付要求写成 `["drawio"]` 或 `["drawio", "pptx", "svg"]`。检查返回的 `outside_canvas` 是否含意外的越界对象。

交付 PDF 时，将 `pdf` 加入 `formats` 即可从场景或支持的 SVG 直接生成。用户已经修改过 `.drawio` 或 `.pptx` 时，用 `export_document_pdf` 读取保存后的文档，按打印布局输出所有页面；`source` 和 `output` 使用含扩展名的绝对路径。

优先用 `render_preview` 读取 JSON 或 SVG，按 `ids` 或 `region` 快速检查局部。PDF 导出后检查 `missing_glyphs`，若有未覆盖字符，选择包含这些字形的本地字体。插件的 Python 环境提供 `resvg` 时，一次请求 `["drawio","png"]` 即可写出原生文件和同尺寸的场景预览。需要核对交付文件在应用内的实际外观时，用 `render_preview` 从该 `.drawio` 或 `.pptx` 生成 PNG，打开 PNG 对照参考图的标签、连接、换行和边界。按存在的问题改对象并重绘。反馈交付文件的路径，预览注明实际渲染器。

需要快速比较修改前后时使用 `preview_diff`，它会生成带有 Before 和 After 标记的并排 PNG。场景 JSON 会自动迁移到当前 `schemaVersion`，旧文件无需手动改写。用 `figurepress_bootstrap` 或命令行 `bootstrap` 查看可选渲染依赖，只有明确传入 `--install` 才会安装 Python 包。

调用 `figurepress_status` 可以查看当前 MCP 进程、已安装版本和渲染能力。若本地诊断正常但会话返回 `Transport closed` 或工具列表仍旧，重新连接 MCP 或重启对应客户端。
