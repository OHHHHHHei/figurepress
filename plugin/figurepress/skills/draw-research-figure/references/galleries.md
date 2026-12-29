# 按构图检索原图

`search_references` 返回论文和预览链接，默认 3 条，最多 10 条。优先用关系和画幅筛选，只有确实需要找某种素材、术语或指定论文时才加 `query`。看图时提炼一句能迁移的安排，例如「固定样品次序，让标注跟随样品」。跳过与当前主张无关的色块、图标和模型结构。

MCP 默认只返回文字和链接。只有需要比较画面时才传 `inline_preview:true`，此时会从图库下载前 3 条结果的原图，用 Pillow 缩至 720 × 420 像素以内。回复先给出检索结果，再附图。用从 1 开始的 `image_index` 对照，原索引有图注时可见 `caption` 摘要。单张图不可用时保留链接并给出 `preview_unavailable`。

## 看结构与视觉标注

[CS Mechanism Diagrams](https://github.com/wengyuechuan/cs-mechanism-diagrams) 的[原始图例索引](https://github.com/wengyuechuan/cs-mechanism-diagrams/blob/main/metadata/figures.json)给出布局、风格、图号与页码。单独查这份索引，避免把该项目导入的主图库快照重复计入。

```json
{"source":"mechanisms","layout":"L04","aspect_ratio":2.2,"limit":2}
```

| 需要看的安排 | 布局代码 |
|---|---|
| 控制变量、分组对照 | L09 多面板 |
| 信号分合、反馈或因果依赖 | L02 分支，L05 关系网络，L07 回路 |
| 表示转换、步骤与时序 | L06 矩阵，L01 顺序，L08 分阶段 |
| 局部、层级、场景 | L04 局部放大，L03 跨层，L11 树状，L10 概念场景 |

可选 `visual`。V01 柔和色块，V02 单色线图，V03 层叠与透视，V04 场景与框图，V05 彩色节点，V06 高对比。以上是上游分类，图中颜色的含义需重新判断。

## 看大范围候选

[Top-Conf Figure Gallery](https://github.com/qwdwqfwq/topconf-paper-figure-gallery) 的[主图索引](https://github.com/qwdwqfwq/topconf-paper-figure-gallery/blob/main/data/figures.json)提供原论文、图型及尺寸。可用 `pattern` 选择 `conceptual` 概念、`teaser` 导读、`framework` 整体、`architecture` 内部结构、`pipeline` 步骤或 `taxonomy` 分类。

```json
{"source":"gallery","pattern":"conceptual","aspect_ratio":1.6,"limit":3}
```

两库均可用 `aspect_ratio` 按宽除以高的相近程度排序。省略时保留索引顺序。`query` 按空格分词，每个词都需出现，忽略大小写。主图库查标题，机制图库还查图注。无结果时先放宽关键词和风格条件。宽高比接近只说明可能排得下。

## 离线与更新

首次检索某个来源会从 GitHub 下载该公开 JSON 到 `~/.cache/figurepress/`。传 `refresh:true` 可更新所选索引。查询只在本机进行，不发送研究内容，检索不下载图片。离线且没有缓存时，直接用[内置案例](design.md)。正常绘图无需访问图库。

```sh
python3 plugin/figurepress/cli.py search-references --source mechanisms --layout L04 --aspect-ratio 2.2 --limit 2
python3 plugin/figurepress/cli.py search-references --pattern conceptual --aspect-ratio 1.6
```

引用原图时保留原作者和论文出处，使用原图前核对相应许可。插件分发自写的案例说明和来源链接。
