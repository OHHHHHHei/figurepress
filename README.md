# FigurePress

[English](README.en.md) · [MIT 许可证](LICENSE)

FigurePress 是一个 Codex 插件，也可以作为命令行工具使用。它把科研流程、图形描述或支持的 SVG 参考图生成可编辑的 draw.io 和 PowerPoint/WPS 文件，还能导出 SVG、矢量 PDF 和 PNG。文字、形状、表格和图表可以继续编辑，公式标签支持斜体与上下标。在 draw.io 中，绑定的箭头随节点移动。在 PPTX 中，绑定的直线随节点移动，弧线和带折点的路径可以逐点编辑。插件也能批量修改已有多页 draw.io 文件中的标签、位置、样式和连接关系。

图形文件直接写入磁盘，生成和修改 draw.io 文件无需启动桌面应用。从已保存的 draw.io 或 PPTX 文档按打印布局导出 PDF 时，分别使用 draw.io Desktop 和 LibreOffice。

[降水观测样图（draw.io）](examples/rainfall.drawio) · [矢量 PDF](output/pdf/rainfall.pdf)

## 使用

在仓库根目录用 Python 3.9 或更新版本运行。

```sh
python3 plugin/figurepress/cli.py examples/rainfall.json --output out/rainfall --formats drawio pptx svg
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

[场景格式](plugin/figurepress/skills/draw-research-figure/references/scene.md) · [SVG 导入范围](plugin/figurepress/skills/draw-research-figure/references/svg.md) · [编辑 draw.io](plugin/figurepress/skills/draw-research-figure/references/drawio.md) · [测速报告](bench/RESULTS.md)

项目以 [Scientific Illustrator](https://github.com/icebird1998/scientific-illustrator) 为功能参考，独立实现绘图和导出。
