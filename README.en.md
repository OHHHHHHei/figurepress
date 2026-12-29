# FigurePress

[简体中文](README.md) · [MIT License](LICENSE)

FigurePress is a scientific illustration plugin for Codex, Antigravity, and Claude Code, with a command-line interface. It turns workflows, scene descriptions, and supported SVG references into editable draw.io and PowerPoint/WPS files. It also exports SVG, vector PDF, and PNG.

The skill starts with what the reader should be able to see or decide. Its [48 design examples](plugin/figurepress/skills/draw-research-figure/references/design.md) cover comparison, paths, correspondence, scale, time, space, evidence and quantities. The [visual guide](plugin/figurepress/skills/draw-research-figure/references/visual.md) explains how to combine line styles, labels and color. You can pick recurring pairs or complete palettes by category count from a [study of 5,813 paper figures](bench/palettes/README.md). The [edge filtering example](examples/edge-filter.json) keeps nodes in place and marks removed edges with dashes and a single accent color. Existing scenes keep their defaults.

For a new figure, the agent can shortlist references from [two galleries](plugin/figurepress/skills/draw-research-figure/references/galleries.md), then open the selected paper to read the full figure, caption and discussion together. Search runs locally and returns publication links and available PDF links. Image requests fetch up to three previews. Drawing and reading the notes work offline.

When a model renders or edits a scene through MCP, it can see a preview and layout warnings in the same response. Supply the final column width to check print legibility and panel coverage. The plugin flags low-contrast text and can check exact conditions and verify that each specified object carries the correct label. Scene previews require resvg and an image-capable client.

FigurePress can arrange modules in rows and columns, expand nodes to fit labels, size the canvas, route around obstacles and preserve native groups. The [dilated convolution example](examples/dilation.json) shows how sample spacing changes coverage while keeping the sample count and grid scale fixed.

Use filled Bézier contours, connector annotations and wrapped labels to explain a mechanism. The [interferometer example](examples/interferometer.json) connects beams to ports inside native groups. The two curves show ideal output power, with zero phase defined at maximum D1 power. The [moving average example](examples/moving-average.json) pairs one calculation with a complete plot. Editing the scene data redraws the traces and interval bands on shared axes. The exported curves, legends and axes remain individually editable. Revise datasets used in line plots through the original scene JSON to keep the curves and linked labels in sync.

Use one dataset for a table, a column chart, and text labels. Editing a linked value with FigurePress updates the other copies on that page, including the embedded Excel data in a PPTX slide. Quality checks flag inconsistent values and locate overflowing table cells. See the [rainfall scene](examples/rainfall.json).

Search existing PPTX or draw.io files by text, edit multiple pages in one batch, and preview a selected area. When you move a node with FigurePress, the plugin adjusts attached straight lines and curved or bent paths that carry FigurePress connection metadata. Moving an obstacle reroutes affected automatic paths. If you drag nodes directly in PowerPoint, adjust freeform paths manually.

Keep the JSON scene to edit labels, positions and shared data by ID and regenerate several formats together. Automatic routes spread connections across each node and avoid occupied segments where possible. Scene PDFs use locally available fallback fonts for multilingual text and math symbols.

Creation and editing run without desktop applications. Native previews and print-layout PDF exports use draw.io Desktop for diagrams and LibreOffice for slides.

[Research components](examples/components.json) · [Rainfall example](examples/rainfall.json) · [draw.io](examples/rainfall.drawio) · [PowerPoint](examples/rainfall.pptx) · [Vector PDF](output/pdf/rainfall.pdf)

## Usage

Run from the repository root with Python 3.9 or later.

```sh
python3 plugin/figurepress/cli.py examples/rainfall.json --output out/rainfall --formats drawio pptx svg
python3 plugin/figurepress/cli.py validate examples/edge-filter.json --target-width-mm 85
```

Save `[{"id":"station","dx":20}]` as `changes.json` to move the first node 20 pixels right. The command saves the updated JSON alongside the rendered files. Use the native editing tools to preserve changes made directly in PowerPoint or draw.io.

```sh
python3 plugin/figurepress/cli.py edit-scene examples/rainfall.json --changes changes.json --output out/revised --formats drawio pptx svg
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

With all three client CLIs installed, run the following command to update the MCP server and drawing skill for all three clients. The installer looks for PNG and PDF support in the current Python environment and the repository’s `.venv`. If needed, it creates or reuses a dedicated FigurePress environment in your home directory and installs the rendering packages there. Automatic setup requires Python 3.10 or later and a system Cairo library.

Use `--python` to select your own interpreter and manage its dependencies yourself. Omit `--install` to build packages only. Reconnect the plugin or restart the clients after updating.

```sh
python3 scripts/package_plugins.py --install
```

Run `python3 scripts/package_plugins.py --doctor` to check plugin versions, drawing skills, MCP tools and the Python interpreter configured for each client. It reports missing scene PNG or PDF support in fresh processes and exits with a nonzero status. Call `figurepress_status` to check the current connection.

[Search, quality checks and previews (Chinese)](plugin/figurepress/skills/draw-research-figure/references/review.md) · [Scene format (Chinese)](plugin/figurepress/skills/draw-research-figure/references/scene.md) · [SVG import](plugin/figurepress/skills/draw-research-figure/references/svg.md) · [PowerPoint editing (Chinese)](plugin/figurepress/skills/draw-research-figure/references/pptx.md) · [draw.io editing](plugin/figurepress/skills/draw-research-figure/references/drawio.md) · [v0.1.0 benchmarks (Chinese)](bench/RESULTS.md)

[Scientific Illustrator](https://github.com/icebird1998/scientific-illustrator) served as a feature reference. FigurePress implements drawing and export independently.

## Native writeback and format conversion

FigurePress can read a generated PPTX or draw.io page back into editable scene JSON. It preserves supported groups, figure roles, dashed outlines, connectors, formulas, tables, single-series column charts and rotated shapes. The importer reverses both ports and waypoints for draw.io start arrows. It lists unsupported objects and their dependent connectors in `issues` and keeps the remaining objects.

Use `inspect-changes` to review position, size, style and data changes by object ID. Use `sync-scene` to write a new scene and regenerate formats, even when nothing changed. Three-way merges compare individual fields and data cells, preserving small numeric differences. Import issues block writeback, and merge conflicts include the original and edited values.

```sh
python3 plugin/figurepress/cli.py import-figure figure.pptx --output out/imported --formats drawio
python3 plugin/figurepress/cli.py inspect-changes scene.json --native edited.pptx
python3 plugin/figurepress/cli.py import-figure deck.pptx --output out/slides --all-pages
python3 plugin/figurepress/cli.py bootstrap
python3 plugin/figurepress/cli.py merge-scene base.json --current current.json --native edited.pptx --output out/merged --formats drawio
python3 plugin/figurepress/cli.py preview-diff before.json after.json --output out/diff.png
python3 plugin/figurepress/cli.py sync-scene scene.json --native edited.pptx --output out/synced --formats drawio pptx
```

Data checks compare dataset row counts, missing or duplicate components, table and chart copies, and column-chart category positions and value labels. Local edits are stored as relative layout changes so a child continues to follow its parent group.
