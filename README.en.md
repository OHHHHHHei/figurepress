# FigurePress

[简体中文](README.md) · [MIT License](LICENSE)

FigurePress is a scientific illustration plugin for Codex, Antigravity, and Claude Code, with a command-line interface. It turns research workflows, scene descriptions, and supported SVG references into editable draw.io diagrams and slides for PowerPoint or WPS. It also exports SVG, vector PDF, and PNG. It lays out and connects ordered nodes and creates matrices, distributions, and repeated structures from compact descriptions. Text, shapes, tables, and charts remain editable. Formula labels support italics, subscripts, and superscripts. Attached arrows follow their nodes in draw.io. In PPTX, attached straight connectors follow their nodes, and you can edit the points of curved or bent paths. Inspect and batch-edit text, positions, styles, and connections on a selected slide or draw.io page. You can also edit individual PowerPoint table cells.

FigurePress creates and edits PPTX and draw.io files directly on disk without launching desktop applications. Exporting a saved draw.io or PPTX document to PDF with its print layout uses draw.io Desktop or LibreOffice, respectively.

[Rainfall example (draw.io)](examples/rainfall.drawio) · [Vector PDF](output/pdf/rainfall.pdf)

## Usage

Run from the repository root with Python 3.9 or later.

```sh
python3 plugin/figurepress/cli.py examples/rainfall.json --output out/rainfall --formats drawio pptx svg
```

You can also pass a supported SVG as input. Install the appropriate optional renderer with Python 3.10 or later to add fast PNG or vector PDF output. PDF export also requires the Cairo system library.

```sh
python3 -m pip install resvg==0.2.0 CairoSVG==2.9.1
python3 plugin/figurepress/cli.py examples/rainfall.json --output out/rainfall --formats drawio png pdf
```

To use FigurePress in Codex, register the marketplace from the repository root, install the plugin, and restart Codex. The plugin uses `python3` from its launch environment.

```sh
codex plugin marketplace add "$(pwd)"
codex plugin add figurepress@figurepress-tools
```

With all three client CLIs installed, run the following command to install or update all three local plugins. Each package includes the MCP server and drawing skill and uses the Python environment running the script. Omit `--install` to build packages only. Restart the clients after updating.

```sh
python3 scripts/package_plugins.py --install
```

[Scene format (Chinese)](plugin/figurepress/skills/draw-research-figure/references/scene.md) · [SVG import](plugin/figurepress/skills/draw-research-figure/references/svg.md) · [PowerPoint editing (Chinese)](plugin/figurepress/skills/draw-research-figure/references/pptx.md) · [draw.io editing](plugin/figurepress/skills/draw-research-figure/references/drawio.md) · [Benchmarks (Chinese)](bench/RESULTS.md)

[Scientific Illustrator](https://github.com/icebird1998/scientific-illustrator) served as a feature reference. FigurePress implements drawing and export independently.
