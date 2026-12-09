# FigurePress

[简体中文](README.md) · [MIT License](LICENSE)

FigurePress is a Codex plugin and command-line tool for scientific illustrations. It turns research workflows, scene descriptions, and supported SVG references into editable draw.io diagrams and slides for PowerPoint or WPS. It also exports SVG, vector PDF, and PNG. Text, shapes, tables, and charts remain editable. Formula labels support italics, subscripts, and superscripts. Attached arrows follow their nodes in draw.io. In PPTX, attached straight connectors follow their nodes, and you can edit the points of curved or bent paths. You can batch-edit labels, positions, styles, and connections in existing multi-page draw.io files.

FigurePress writes diagram files directly to disk, so creating and editing them works without launching draw.io Desktop. Exporting a saved draw.io or PPTX document to PDF with its print layout uses draw.io Desktop or LibreOffice, respectively.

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

[Scene format (Chinese)](plugin/figurepress/skills/draw-research-figure/references/scene.md) · [SVG import](plugin/figurepress/skills/draw-research-figure/references/svg.md) · [draw.io editing](plugin/figurepress/skills/draw-research-figure/references/drawio.md) · [Benchmarks (Chinese)](bench/RESULTS.md)

[Scientific Illustrator](https://github.com/icebird1998/scientific-illustrator) served as a feature reference. FigurePress implements drawing and export independently.
