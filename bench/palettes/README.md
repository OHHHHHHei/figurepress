# 论文主图用色统计

FigurePress 收录[两份各 100 项的榜单](../../plugin/figurepress/gallery_palettes.json)，分别按色对共现和整套配色的出现图数排序。每组展示的 HEX 都从同一张缩略图提取，实际使用可参阅[配色指南](../../plugin/figurepress/skills/draw-research-figure/references/visual.md)。查榜和绘图均可离线进行。

## 样本

2026 年 12 月 27 日使用 [Top-Conf Figure Gallery](https://github.com/qwdwqfwq/topconf-paper-figure-gallery) 的 5,595 张图和 [CS Mechanism Diagrams](https://github.com/wengyuechuan/cs-mechanism-diagrams) 的 223 张原选图。后者另行导入的图库快照未重复计入。以同题论文为线索，目视确认并剔除 5 张重复裁图。合计 5,813 张，按标题归一化得 5,731 篇。补充库也收录期刊，年份及来源沿用图库标签。

| 识别到的色族数 | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | ≥9 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 图数 | 509 | 586 | 920 | 1,111 | 1,036 | 741 | 439 | 233 | 126 | 112 |

0 表示未检出达到阈值的平坦彩色块。细线、小色标、渐变可能遗漏，照片和热图也可能带入内容色。频次描述这两份图库中的用色情况，不能说明作者的审美偏好。

| 同时出现的色族 | 出现图数 | 仅有这两种的图数 | 代表色值 |
|---|---:|---:|---|
| 浅蓝、浅绿 | 1,171 | 73 | `#D9E6F7` `#E3F0DE` |
| 浅蓝、淡黄 | 935 | 69 | `#DAE7F7` `#FFF6D9` |
| 浅蓝、浅杏 | 893 | 67 | `#DCE9FA` `#FBE6D3` |

主图库单独统计时，浅蓝与浅绿共同出现在 1,136 张图中。两库合并后，排除标注为 2027 年的 1,292 张图，该组合仍居首位，共 841 / 4,521 张。把全局分组从 32 族改为 24 和 40 族时，浅蓝与浅绿仍居首位，分别为 1,251 和 824 张。具体频次及靠后的名次对分组粒度敏感。

## 如何计算

1. 缩到最长边不超过 900 px，透明区域按白底处理。每隔两个像素采样，在 5 × 5 邻域内取九点，保留每个 RGB 通道极差均不超过 12 的位置。
2. RGB 通道每 8 级合为一档，计算各档均值的 OKLab 坐标。排除色度低于 0.016 或明度低于 0.20 的近中性和暗色。色度轴放大 1.5 倍，从大到小以半径 0.035 合并相近像素档。
3. 峰值档至少覆盖采样点的 0.045%。合并后至少占全部采样点的 0.15% 和彩色平坦样本的 2%，其中至少 40% 聚集在峰值半径 0.012 内。取峰值档最常见的实际 RGB。
4. 每个局部主色等权。保持色相与明度，将色度 C 映射为 0.52√C，在这个空间用 KMeans 分成 32 族。同图同族仅保留面积最大的色块。每个无序色对每图计一次。整套榜要求识别出的色族集合完全一致，至少两族。按图数降序，同频按色族编号排序。选出与该组合各族中心的平方距离之和最小的一张样本展示色值。
5. `count` 是图数，`exclusive` 是仅出现所列色族的图数，`papers` 是归一化标题数，`main` 和 `through_2026` 分别是主图库及截至 2026 年子集内的图数。`share` 的分母为全部 5,813 张图。

## 复现

仅重新统计需要 Pillow、NumPy 和 scikit-learn。将两个上游仓库按原目录分别放在同一目录下的 `gallery/` 和 `mechanisms/`，主图库保留 `images/`，补充库保留索引中 `preview` 指向的文件。在此项目根目录运行以下命令，替换第一行的路径。

```sh
source_dir=/path/to/sources
mkdir -p out/colors
cp "$source_dir/gallery/data/figures.json" out/colors/gallery.json
cp "$source_dir/mechanisms/metadata/figures.json" out/colors/mechanisms.json
python3 bench/palettes/extract.py "$source_dir" --cache out/colors --out out/colors/extracted.json
python3 bench/palettes/rank.py out/colors/extracted.json --cache out/colors --out out/colors --groups 32
```

输出包括逐图的 `figures.csv`、三份排行 `color.csv`、`pair.csv`、`set.csv` 和插件用的 `gallery_palettes.json`。上游更新后图数和排名可能改变。色板 ID 对应本次快照，重做统计时需保留旧场景依赖的色值。插件仅附带聚合数据和论文链接。
