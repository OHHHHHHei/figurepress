# FigurePress

[简体中文](README.md) · [MIT License](LICENSE)

FigurePress is a scientific illustration plugin for Codex, Antigravity, and Claude Code, with a command-line interface. It turns workflows, scene descriptions, and supported SVG references into editable draw.io and PowerPoint/WPS files. It also exports SVG, vector PDF, and PNG.

Lay out branches and joins, route around obstacles, and keep related objects in native groups. Compact components draw neural networks, feature maps, and scaled dot-product attention. A read-only check flags potential text overflow, overlaps, and paths through nodes.

Use one dataset for a table, a column chart, and text labels. Editing a linked value with FigurePress updates the other copies on that page, including the embedded Excel data in a PPTX slide. Quality checks flag inconsistent values and locate overflowing table cells. See the [rainfall scene](examples/rainfall.json).

Search existing PPTX or draw.io files by text, edit multiple pages in one batch, and preview a selected area. When you move a node with FigurePress, the plugin adjusts attached straight lines and curved or bent paths that carry FigurePress connection metadata. Moving an obstacle reroutes affected automatic paths. If you drag nodes directly in PowerPoint, adjust freeform paths manually.

Keep the JSON scene to edit labels, positions and shared data by ID and regenerate several formats together. Automatic routes spread connections across each node and avoid occupied segments where possible. Scene PDFs use locally available fallback fonts for multilingual text and math symbols.

Creation and editing run without desktop applications. Native previews and print-layout PDF exports use draw.io Desktop for diagrams and LibreOffice for slides.

[Research components](examples/components.json) · [Rainfall example](examples/rainfall.drawio) · [Vector PDF](output/pdf/rainfall.pdf)

## Usage

Run from the repository root with Python 3.9 or later.

```sh
python3 plugin/figurepress/cli.py examples/rainfall.json --output out/rainfall --formats drawio pptx svg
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

[Search, quality checks and previews (Chinese)](plugin/figurepress/skills/draw-research-figure/references/review.md) · [Scene format (Chinese)](plugin/figurepress/skills/draw-research-figure/references/scene.md) · [SVG import](plugin/figurepress/skills/draw-research-figure/references/svg.md) · [PowerPoint editing (Chinese)](plugin/figurepress/skills/draw-research-figure/references/pptx.md) · [draw.io editing](plugin/figurepress/skills/draw-research-figure/references/drawio.md) · [Benchmarks (Chinese)](bench/RESULTS.md)

[Scientific Illustrator](https://github.com/icebird1998/scientific-illustrator) served as a feature reference. FigurePress implements drawing and export independently.

## Native writeback and format conversion

v0.9.1 can read a FigurePress-generated PPTX or draw.io page back into editable scene JSON. Supported groups, connectors, formulas, tables, single-series column charts and rotated shapes stay editable. The importer reverses both ports and waypoints for draw.io start arrows. It lists unsupported objects and their dependent connectors in `issues` and keeps the remaining objects.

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
