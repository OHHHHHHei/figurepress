# 按构图检索原图

`search_references` 返回论文和预览链接，默认 3 条，最多 10 条。优先用关系和画幅筛选，只有确实需要找某种素材、术语或指定论文时才加 `query`。看图时提炼一句能迁移的安排，例如「固定样品次序，让标注跟随样品」。跳过与当前主张无关的色块、图标和模型结构。

MCP 默认只返回文字和链接。只有需要比较画面时才传 `inline_preview:true`，此时会从图库下载前 3 条结果的原图，用 Pillow 缩至 720 × 420 像素以内。回复先给出检索结果，再附图。用从 1 开始的 `image_index` 对照，原索引有图注时可见 `caption` 摘要。单张图不可用时保留链接并给出 `preview_unavailable`。

## 对照两个已发表的解法

```json
{"study":"selection","inline_preview":true}
```

下面每组给同一个设计问题提供两种取舍。六张都是 [Top-Conf Figure Gallery](https://github.com/qwdwqfwq/topconf-paper-figure-gallery) 中可查的论文图 1。看 `image_index` 对应的实际图像，再读 `question`、`observe` 和 `avoid`。最后一项说明把这种安排用错场景会造成什么误读。图库裁图可能切掉标题或图例。依赖这些细节时，按 `paper` 和 PDF 页序 `page` 核对原页。

| study | 读者要找什么 | 两张图分别怎样回答 |
|---|---|---|
| `selection` | 哪些对象留下，还是选中哪条路径 | [TopV，CVPR 2025](https://openaccess.thecvf.com/content/CVPR2025/html/Yang_TopV_Compatible_Token_Pruning_with_Inference_Time_Optimization_for_Fast_CVPR_2025_paper.html) 固定词元位置。[Routing and Cascading，ICML 2025](https://proceedings.mlr.press/v267/dekoninck25a.html) 并列三种决策，区分可选路径与实际路径。 |
| `paths` | 物理方向，还是依赖层级 | [N3DNet，CVPR 2025](https://openaccess.thecvf.com/content/CVPR2025/html/Zhou_All-Optical_Nonlinear_Diffractive_Deep_Network_for_Ultrafast_Image_Denoising_CVPR_2025_paper.html) 把光束与反馈分开。[I/O Complexity of Attention，ICML 2024](https://proceedings.mlr.press/v235/saha24a.html) 用横带截取求和树的一层。 |
| `comparison` | 跨阶段追踪身份，还是比较响应 | [CROMA，NeurIPS 2023](https://proceedings.neurips.cc/paper_files/paper/2023/hash/11822e84689e631615199db3b75cd0e4-Abstract-Conference.html) 跨阶段固定两种模态的色义。[Alternating Gradient Flows，NeurIPS 2025](https://proceedings.neurips.cc/paper_files/paper/2025/hash/06cbd2e81dfbd3bb4cb0abce95b32584-Abstract-Conference.html) 让每个结构与对应曲线上下对齐。 |

记录一条能复核的设计选择。例如对齐节点，让读者看清哪条边消失。检查成图时回看所选原图，追踪同一个阅读动作。不同领域可以借用相同关系。若读者要找支流汇入的位置，按河网摆断面。若要看枯水期和丰水期的浓度差异，改用共轴观测和误差范围。仅凭汇入处附近的跳变不能归因。

色号为图库 JPEG 的近似取样，压缩与缩放会改变像素。先确定颜色指的是对象、状态还是路径，再检查文字和细线的对比度。这里只分发[原图索引和阅读笔记](studies.json)。缩略图需要网络和 Pillow。内置两图索引可离线查，`refresh` 只适用于下方两个完整索引。

```sh
python3 plugin/figurepress/cli.py search-references --study paths
```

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

首次检索某个完整图库会从 GitHub 下载该公开 JSON 到 `~/.cache/figurepress/`。传 `refresh:true` 可更新所选索引。查询只在本机进行，不发送研究内容，默认不下载图片。没有图像时可以用[内置案例](design.md)规划，说明未看过原图。正常绘图无需访问图库。

```sh
python3 plugin/figurepress/cli.py search-references --source mechanisms --layout L04 --aspect-ratio 2.2 --limit 2
python3 plugin/figurepress/cli.py search-references --pattern conceptual --aspect-ratio 1.6
```

引用原图时保留原作者和论文出处，使用原图前核对相应许可。插件分发自写的案例说明和来源链接。
