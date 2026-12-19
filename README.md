# FigurePress

[English](README.en.md) · [MIT 许可证](LICENSE)

FigurePress 是适用于 Codex、Antigravity 和 Claude Code 的科研绘图插件，也可以在命令行使用。给出研究流程、场景描述或支持的 SVG 参考图，就能生成可编辑的 draw.io 和 PowerPoint/WPS 文件，并导出 SVG、矢量 PDF 和 PNG。

插件可以自动排列分支和汇合节点、绕开障碍、保留原生分组，还能用简短的描述画神经网络、特征图和注意力模块。质量检查会提示可能溢出的文字、重叠的图元和穿过节点的连线。

一组数据可以同时用于表格、柱状图和文字标签。用插件修改其中一处，同页绑定的数据会一起更新，包括 PPTX 内嵌的 Excel 数据。质量检查可以找出数值不一致的地方，并标出可能放不下文字的表格单元格。见[降水观测场景](examples/rainfall.json)。

修改已有 PPTX 或 draw.io 文件时，可以按文字查找对象，一次修改多个页面，再预览指定区域。用插件移动节点时，绑定的直线和带有 FigurePress 连接信息的曲线、折线会一起调整。移动障碍物时，受影响的自动折线会重新绕行。直接在 PowerPoint 里拖动节点时，自由曲线需要手动调整。

保留场景 JSON 后，可以按对象 ID 修改文字、位置和共享数据，一次更新多种格式。自动布线会为同一节点的多条连线分配连接点，并尽量避开已经占用的路径。场景 PDF 会为中文和数学符号选择本机可用的备用字体。

生成和编辑文件无需启动桌面应用。按已保存文档的打印布局预览和导出 PDF 时，draw.io 使用 draw.io Desktop，PPTX 使用 LibreOffice。

[科研组件示例](examples/components.json) · [降水观测样图](examples/rainfall.drawio) · [矢量 PDF](output/pdf/rainfall.pdf)

## 使用

在仓库根目录用 Python 3.9 或更新版本运行。

```sh
python3 plugin/figurepress/cli.py examples/rainfall.json --output out/rainfall --formats drawio pptx svg
```

例如把 `[{"id":"station","dx":20}]` 保存为 `changes.json`，运行下面的命令会将第一个节点右移 20 像素，并写出新的场景 JSON 和图稿。已经在原生文件中完成的手工修改需要用对应的原生编辑工具保留。

```sh
python3 plugin/figurepress/cli.py edit-scene examples/rainfall.json --changes changes.json --output out/revised --formats drawio pptx svg
```

输入也可以是支持的 SVG 文件。要加上快速 PNG 或矢量 PDF，在 Python 3.10 或更新版本的环境中安装相应依赖。PDF 还需要系统的 Cairo 库。

```sh
python3 -m pip install resvg==0.2.0 CairoSVG==2.9.1
python3 plugin/figurepress/cli.py examples/rainfall.json --output out/rainfall --formats drawio png pdf
```

在 Codex 中使用时，从仓库根目录注册插件并安装，然后重启 Codex。插件使用启动环境里的 `python3`。

```sh
codex plugin marketplace add "$(pwd)"
codex plugin add figurepress@figurepress-tools
```

三个客户端的命令行工具都已安装时，运行下面的命令即可统一安装或更新本地插件。每个包都包含 MCP 服务和绘图 Skill，默认使用运行脚本的 Python 环境。省略 `--install` 可只打包。更新后重启客户端。

```sh
python3 scripts/package_plugins.py --install
```

运行 `python3 scripts/package_plugins.py --doctor` 可以核对本地插件版本、绘图 Skill 和新启动的 MCP 服务提供的工具。要核对当前会话，请调用 `figurepress_status`。场景 JSON 和 SVG 默认使用内置渲染器快速预览，PPTX 和 draw.io 预览使用原生文档。

[查询、质量检查与预览](plugin/figurepress/skills/draw-research-figure/references/review.md) · [场景格式](plugin/figurepress/skills/draw-research-figure/references/scene.md) · [SVG 导入范围](plugin/figurepress/skills/draw-research-figure/references/svg.md) · [编辑 PPTX](plugin/figurepress/skills/draw-research-figure/references/pptx.md) · [编辑 draw.io](plugin/figurepress/skills/draw-research-figure/references/drawio.md) · [测速报告](bench/RESULTS.md)

项目以 [Scientific Illustrator](https://github.com/icebird1998/scientific-illustrator) 为功能参考，独立实现绘图和导出。

## 原生文件回写与格式转换

v0.9.0 可以读取 FigurePress 生成的 PPTX 或 draw.io 页面，恢复为可编辑的场景 JSON。支持的分组、连线、公式、表格、单系列柱状图、旋转图形和 draw.io 起点箭头会保留为原生对象。手动修改后，用 `inspect-changes` 查看稳定对象 ID 的差异，用 `sync-scene` 将支持的修改写回新场景并重新生成其他格式。无法可靠判断的对象会列在 `issues` 中。MCP 和命令行入口共用格式校验，三方合并会返回基础值和数据行冲突详情。

```sh
python3 plugin/figurepress/cli.py import-figure figure.pptx --output out/imported --formats drawio
python3 plugin/figurepress/cli.py inspect-changes scene.json --native edited.pptx
python3 plugin/figurepress/cli.py import-figure deck.pptx --output out/slides --all-pages
python3 plugin/figurepress/cli.py bootstrap
python3 plugin/figurepress/cli.py merge-scene base.json --current current.json --native edited.pptx --output out/merged --formats drawio
python3 plugin/figurepress/cli.py preview-diff before.json after.json --output out/diff.png
python3 plugin/figurepress/cli.py sync-scene scene.json --native edited.pptx --output out/synced --formats drawio pptx
```

数据检查会核对共享数据的行数、缺失或重复组件、表格与图表副本，以及柱状图的类别位置和数值标签。局部编辑会保存为相对布局修改，父组移动时子对象仍跟随。
