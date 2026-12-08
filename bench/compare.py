"""Time the public MCP tools on one two-lane scientific workflow, including file I/O."""

from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[1]
SVG_REFERENCE_FORMATS = {'svg-reference': 'pptx', 'svg-to-drawio': 'drawio'}
FIGUREPRESS_ONLY = SVG_REFERENCE_FORMATS.keys() | {'rainfall-pdf'}
PREVIEW_FORMATS = {'pptx-preview', 'drawio-preview', 'drawio-fast-preview'}
NS = {
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
}


def fixture():
    items = [{"id": "heading", "kind": "text", "x": 40, "y": 20, "w": 880, "h": 40,
              "text": "Parallel measurement pipelines", "fill": "none", "stroke": "none",
              "strokeWidth": 0, "fontSize": 22, "fontFamily": "Helvetica", "bold": True,
              "textColor": "#111827", "align": "center"}]
    for lane, x in (("A", 148), ("B", 562)):
        for row, (stage, kind, fill) in enumerate([
            ("Observe", "roundRect", "#DEF1F7"), ("Calibrate", "rect", "#E8F2DF"),
            ("Estimate", "rect", "#FFF0CF"), ("Validate", "roundRect", "#E5ECFB"),
        ]):
            items.append({"id": f"{lane}{row}", "kind": kind, "x": x, "y": 60 + row * 162,
                          "w": 250, "h": 74, "text": f"{stage} {lane}", "fill": fill,
                          "stroke": "#32546C", "strokeWidth": 2, "fontSize": 20,
                          "fontFamily": "Arial", "textColor": "#173752", "align": "center"})
    for lane in ("A", "B"):
        for row in range(3):
            items.append({"id": f"{lane}-step{row}", "kind": "line", "from": f"{lane}{row}",
                          "to": f"{lane}{row + 1}", "fromSide": "bottom", "toSide": "top",
                          "arrow": True, "stroke": "#32546C", "strokeWidth": 2})
    return {"width": 960, "height": 720, "background": "#FFFFFF", "items": items}


def original_arguments(scene, fmt):
    operations, vertices, edges = [], [], []
    # Upstream's default slide measures 10 x 7.5 inches. Its PPTX API uses points.
    for item in scene["items"]:
        style = {"line_color": item["stroke"], "line_width": 0.75 * item["strokeWidth"]}
        if item["kind"] == "text":
            operations.append(dict(type="add_textbox", slide_index=1, name=item["id"], text=item["text"],
                                   left=item["x"] * 0.75, top=item["y"] * 0.75,
                                   width=item["w"] * 0.75, height=item["h"] * 0.75,
                                   font_size=item["fontSize"] * 0.75, font_name=item["fontFamily"],
                                   font_color=item["textColor"], bold=True, alignment="center", vertical_alignment="middle"))
        elif item["kind"] == "line":
            operations.append(dict(type="add_connector", slide_index=1, name=item["id"],
                                   source_name=item["from"], target_name=item["to"],
                                   source_site=3, target_site=1, connector_type="straight",
                                   end_arrow="triangle", **style))
            edges.append(dict(id=item["id"], source=item["from"], target=item["to"],
                              color=item["stroke"], width=item["strokeWidth"], end_arrow="block",
                              exit_x=0.5, exit_y=1, entry_x=0.5, entry_y=0))
        else:
            rounded = item["kind"] == "roundRect"
            operations.append(dict(type="add_shape", slide_index=1, name=item["id"],
                                   shape="rounded_rectangle" if rounded else "rectangle",
                                   left=item["x"] * 0.75, top=item["y"] * 0.75,
                                   width=item["w"] * 0.75, height=item["h"] * 0.75,
                                   fill_color=item["fill"], text=item["text"],
                                   font_size=item["fontSize"] * 0.75, font_name=item["fontFamily"],
                                   font_color=item["textColor"], alignment="center",
                                   vertical_alignment="middle", **style))
            vertices.append(dict(id=item["id"], shape="rounded" if rounded else "rectangle",
                                 x=item["x"], y=item["y"], width=item["w"], height=item["h"],
                                 label=item["text"], font_color=item["textColor"], font_size=item["fontSize"],
                                 fill_color=item["fill"], stroke_color=item["stroke"],
                                 stroke_width=item["strokeWidth"], custom_style="fontFamily=Arial;align=center;"))
    if fmt == "pptx":
        return {"operations": operations, "step_delay_ms": 0, "pacing_mode": "fast", "host_application": "wps"}
    # This tool always adds one editable title at (40, 20) in a 40px tall text box.
    return {"workflow_context": "explicit-file-only-request", "title": scene["items"][0]["text"], "vertices": vertices, "edges": edges,
            "canvas": {"width": scene["width"], "height": scene["height"], "background": scene["background"], "grid": False}}


class McpClient:
    def __init__(self, command, env):
        self.proc = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=env)
        self.seq = 0

    def close(self):
        self.proc.stdin.close()
        self.proc.wait(timeout=10)
        self.proc.stdout.close()

    def write(self, msg):
        self.proc.stdin.write(json.dumps({"jsonrpc": "2.0", **msg}, separators=(",", ":")).encode() + b"\n")
        self.proc.stdin.flush()

    def request(self, method, params):
        self.seq += 1
        self.write({"id": self.seq, "method": method, "params": params})
        line = self.proc.stdout.readline()
        if not line:
            raise RuntimeError(f"{method}: server exited with {self.proc.poll()}")
        result = json.loads(line)
        if result.get("id") != self.seq or "error" in result:
            raise RuntimeError(result)
        return result["result"]

    def initialize(self):
        self.request("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                    "clientInfo": {"name": "figurepress-benchmark", "version": "1"}})
        self.write({"method": "notifications/initialized"})

    def tool(self, name, args):
        result = self.request("tools/call", {"name": name, "arguments": args})
        if result.get("isError"):
            raise RuntimeError(result["content"][0]["text"])
        return result


def preview_pptx(path, stem):
    """Use the same headless slide renderer and rasterizer for both PPTX files."""
    with tempfile.TemporaryDirectory(dir=stem.parent) as profile:
        subprocess.run(["soffice", "-env:UserInstallation=" + Path(profile).as_uri(), "--headless",
                        "--convert-to", "pdf", "--outdir", str(stem.parent), str(path)],
                       check=True, stdout=subprocess.DEVNULL, timeout=90)
    pdf = stem.parent / path.with_suffix(".pdf").name
    subprocess.run(["pdftoppm", "-f", "1", "-l", "1", "-r", "96", "-singlefile", "-png", str(pdf), str(stem)],
                   check=True, timeout=30)


def draw(client, engine, fmt, scene, original, stem):
    if fmt == "rainfall-pdf":
        client.tool("render_figure", {"scene_path": str(ROOT / "examples/rainfall.json"),
                                      "output": str(stem), "formats": ["pdf"]})
        return stem.with_suffix(".pdf")
    if fmt in SVG_REFERENCE_FORMATS:
        target = SVG_REFERENCE_FORMATS[fmt]
        client.tool("render_svg_reference", {"source": str(ROOT / "examples/reference.svg"),
                                             "output": str(stem), "formats": [target]})
        return stem.with_suffix("." + target)
    if fmt == "drawio-fast-preview" and engine == "figurepress":
        client.tool("render_figure", {"scene": scene, "output": str(stem), "formats": ["drawio", "png"]})
        return stem.with_suffix(".drawio")
    if fmt in ("drawio-preview", "drawio-fast-preview"):
        from preview import render_preview
        path = draw(client, engine, "drawio", scene, original, stem)
        render_preview(path, stem.with_suffix(".png"), width=scene["width"])
        return path
    if fmt == "pptx-preview":
        path = draw(client, engine, "pptx", scene, original, stem)
        preview_pptx(path, stem)
        return path
    if engine == "figurepress":
        client.tool("render_figure", {"scene": scene, "output": str(stem), "formats": [fmt]})
        return stem.with_suffix("." + fmt)
    if fmt == "drawio":
        path = stem.with_suffix(".drawio")
        client.tool("drawio_create_diagram", {**original, "output_path": str(path)})
        return path
    result = client.tool("powerpoint_new_presentation", {"host_application": "wps"})
    path = Path(result["structuredContent"]["path"])
    client.tool("powerpoint_draw_sequence", original)
    return path  # This managed path already holds the finished, editable file.


def verify_pptx(path, scene):
    nodes = {item["text"]: item for item in scene["items"] if item["kind"] != "line"}
    with ZipFile(path) as package:
        slide = ET.fromstring(package.read("ppt/slides/slide1.xml"))
        presentation = ET.fromstring(package.read("ppt/presentation.xml"))
    size = presentation.find("p:sldSz", NS)
    assert [int(size.get(k)) for k in ("cx", "cy")] == [scene[k] * 9525 for k in ("width", "height")]
    tree = slide.find("p:cSld/p:spTree", NS)
    native_ids, edges = {}, []
    for shape in tree:
        tag = shape.tag.rsplit("}", 1)[-1]
        if tag in ("nvGrpSpPr", "grpSpPr"):
            continue
        if tag == "cxnSp":
            conn = shape.find("p:nvCxnSpPr/p:cNvCxnSpPr", NS)
            start, end = [conn.find("a:" + key, NS) for key in ("stCxn", "endCxn")]
            assert (start.get("idx"), end.get("idx")) == ("2", "0")
            assert shape.find("p:spPr/a:ln/a:tailEnd", NS).get("type") == "triangle"
            edges.append((start.get("id"), end.get("id")))
            continue
        assert tag == "sp", f"unexpected PowerPoint shape {tag}"
        label = "".join(s.text or "" for s in shape.findall(".//a:t", NS))
        item = nodes[label]
        font = shape.find(".//a:rPr", NS)
        assert int(font.get("sz")) == item["fontSize"] * 75
        assert font.find("a:solidFill/a:srgbClr", NS).get("val").upper() == item["textColor"][1:]
        ident = shape.find("p:nvSpPr/p:cNvPr", NS).get("id")
        native_ids[ident] = item["id"]
        if item["kind"] == "text":
            assert shape.find("p:nvSpPr/p:cNvSpPr", NS).get("txBox") in ("1", "true")
        else:
            assert shape.find("p:spPr/a:prstGeom", NS).get("prst") == item["kind"]
            assert shape.find("p:spPr/a:solidFill/a:srgbClr", NS).get("val").upper() == item["fill"][1:]
        transform = shape.find("p:spPr/a:xfrm", NS)
        for part, attr, dimension in [("off", "x", "x"), ("off", "y", "y"), ("ext", "cx", "w"), ("ext", "cy", "h")]:
            assert int(transform.find("a:" + part, NS).get(attr)) == item[dimension] * 9525
    assert len(native_ids) == len(nodes) and set(native_ids.values()) == {i["id"] for i in nodes.values()}
    return [(native_ids[a], native_ids[b]) for a, b in edges]


def verify_drawio(path, scene):
    nodes = {item["text"]: item for item in scene["items"] if item["kind"] != "line"}
    model = ET.parse(path).find(".//mxGraphModel")
    assert [float(model.get(k)) for k in ("pageWidth", "pageHeight")] == [scene["width"], scene["height"]]
    native_ids, edges = {}, []
    for cell in model.iter("mxCell"):
        if cell.get("vertex") == "1":
            item = nodes[cell.get("value")]
            native_ids[cell.get("id")] = item["id"]
            geom = cell.find("mxGeometry")
            assert [float(geom.get(k, 0)) for k in ("x", "y", "width", "height")] == [item[k] for k in ("x", "y", "w", "h")]
            style = cell.get("style").lower().split(";")
            assert ("fillcolor=" + item["fill"].lower()) in style
            assert ("fontcolor=" + item["textColor"].lower()) in style
            assert float(next(v.split("=", 1)[1] for v in style if v.startswith("fontsize="))) == item["fontSize"]
            assert ("rounded=1" in style) == (item["kind"] == "roundRect")
        elif cell.get("edge") == "1":
            edges.append((cell.get("source"), cell.get("target")))
            style = dict(v.split("=", 1) for v in cell.get("style").split(";") if "=" in v)
            assert style.get("endArrow") not in (None, "none")
            assert [float(style[k]) for k in ("exitX", "exitY", "entryX", "entryY")] == [0.5, 1, 0.5, 0]
    assert len(native_ids) == len(nodes) and set(native_ids.values()) == {i["id"] for i in nodes.values()}
    return [(native_ids[a], native_ids[b]) for a, b in edges]


def verify_reference(path):
    svg = ET.parse(ROOT / "examples/reference.svg").getroot()
    ids = {item.get("id") for item in svg.iter() if item.get("id") and not item.tag.endswith("}marker")}
    texts = {item.text for item in svg.iter() if item.tag.endswith("}text")}
    if path.suffix == ".drawio":
        model = ET.parse(path).find(".//mxGraphModel")
        assert [float(model.get(k)) for k in ("pageWidth", "pageHeight")] == [float(svg.get(k)) for k in ("width", "height")]
        vertices = {cell.get("id"): cell for cell in model.findall('.//mxCell[@vertex="1"]')}
        edges = {cell.get("id"): cell for cell in model.findall('.//mxCell[@edge="1"]')}
        assert set(vertices) | set(edges) == {"n-" + i for i in ids}
        assert len(vertices) == 8 and len(edges) == 2
        for item in svg.iter():
            if item.tag.endswith("}text"):
                cell = vertices["n-" + item.get("id")]
                assert cell.get("value") == item.text and "text" in cell.get("style").split(";")
        for name, shape in (("station", "rectangle"), ("check", "rhombus"), ("series", "ellipse")):
            assert ("shape=" + shape) in vertices["n-" + name].get("style").split(";")
        for name, source, target in (("observe", "station", "check"), ("publish", "check", "series")):
            edge = edges["n-" + name]
            assert (edge.get("source"), edge.get("target")) == ("n-" + source, "n-" + target)
            style = dict(s.split("=", 1) for s in edge.get("style").split(";") if "=" in s)
            assert style["endArrow"] != "none"
            assert [float(style[k]) for k in ("exitX", "exitY", "entryX", "entryY")] == [1, 0.5, 0, 0.5]
        return
    with ZipFile(path) as package:
        slide = ET.fromstring(package.read("ppt/slides/slide1.xml"))
    tree = slide.find("p:cSld/p:spTree", NS)
    editable = tree.findall("p:sp", NS) + tree.findall("p:cxnSp", NS)
    assert len(editable) == len(ids) and not tree.findall("p:pic", NS)
    assert {item.find(".//p:cNvPr", NS).get("name") for item in editable} == ids
    assert {item.text for item in tree.findall(".//a:t", NS)} == texts


def verify(path, scene, fmt, stem):
    if fmt == "rainfall-pdf":
        text = subprocess.check_output(["pdftotext", "-enc", "UTF-8", str(path), "-"], encoding="utf-8")
        compact = "".join(text.split())
        assert all(label in compact for label in ("降水观测与周累计雨量", "记录逐日雨量", "6.2", "9.1", "4.8"))
        return
    if fmt in SVG_REFERENCE_FORMATS:
        verify_reference(path)
        return
    if fmt in PREVIEW_FORMATS:
        from PIL import Image, ImageStat
        with Image.open(stem.with_suffix(".png")) as image:
            assert image.size == (scene["width"], scene["height"])
            assert min(ImageStat.Stat(image.convert("RGB")).stddev) > 0
    actual = (verify_drawio if path.suffix == ".drawio" else verify_pptx)(path, scene)
    expected = [(item["from"], item["to"]) for item in scene["items"] if item["kind"] == "line"]
    assert sorted(actual) == sorted(expected), (path, actual, expected)


def ms(started):
    return (time.perf_counter_ns() - started) / 1e6


def sample(engine, fmt, args, temp, scene):
    if engine == "figurepress":
        original = None
        cmd = [sys.executable, str(ROOT / "plugin/figurepress/server.py")]
    else:
        drawio = fmt in ("drawio", "drawio-preview", "drawio-fast-preview")
        original = original_arguments(scene, "drawio" if drawio else "pptx")
        upstream_scripts = args.upstream / "plugins/scientific-illustrator/scripts"
        cmd = ["node", str(upstream_scripts / ("server.mjs" if drawio else "powerpoint-server.mjs"))]
    series = {"startup": [], "cold": [], "warm": []}
    env = dict(os.environ, SCIENTIFIC_ILLUSTRATOR_PPT_BACKEND="ooxml", SCIENTIFIC_ILLUSTRATOR_POWERPOINT_SYNC="0",
               SCIENTIFIC_ILLUSTRATOR_PYTHON=sys.executable, SCIENTIFIC_ILLUSTRATOR_STATE_DIR=str(temp / "state"))
    for cold in range(args.cold):
        started = time.perf_counter_ns()
        client = McpClient(cmd, env)
        try:
            client.initialize()
            series["startup"].append(ms(started))
            stem = temp / f"{engine}-{fmt}-cold{cold}"
            path = draw(client, engine, fmt, scene, original, stem)
            series["cold"].append(ms(started))
            verify(path, scene, fmt, stem)
            if cold == args.cold - 1:
                for warm in range(args.warm):
                    stem = temp / f"{engine}-{fmt}-warm{warm}"
                    started = time.perf_counter_ns()
                    path = draw(client, engine, fmt, scene, original, stem)
                    series["warm"].append(ms(started))
                    verify(path, scene, fmt, stem)
        finally:
            client.close()
    return series


def summary(values):
    return {"p50_ms": round(statistics.median(values), 3),
            "p95_ms": round(sorted(values)[math.ceil(0.95 * len(values)) - 1], 3)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--upstream", type=Path, default=ROOT.parent / "scientific-illustrator")
    parser.add_argument("--cold", type=int, default=5, help="new server processes per backend and format")
    parser.add_argument("--warm", type=int, default=20, help="further figures on the last persistent server")
    parser.add_argument("--formats", nargs="+", choices=["pptx", "drawio", "svg-reference", "svg-to-drawio", "pptx-preview", "drawio-preview", "drawio-fast-preview", "rainfall-pdf"],
                        default=["pptx", "drawio"], help="SVG reference and rainfall PDF modes measure FigurePress only. Rainfall PDF checks use pdftotext. PNG checks use Pillow.")
    parser.add_argument("--engines", nargs="+", choices=["original", "figurepress"], default=["original", "figurepress"])
    args = parser.parse_args()
    if args.cold <= 0 or args.warm <= 0:
        parser.error("cold and warm sample counts must be positive")
    if __debug__ is False:
        parser.error("enable Python assertions for the artifact comparisons (remove -O)")
    if any(fmt in args.formats for fmt in ("drawio-preview", "drawio-fast-preview")):
        sys.path.insert(0, str(ROOT / "plugin/figurepress"))
        import preview  # Load the shared CLI adapter before either engine is timed.
    scene = fixture()
    with tempfile.TemporaryDirectory(prefix="figurepress-bench-") as directory:
        for fmt in args.formats:
            measurements = {}
            for engine in args.engines:
                if fmt in FIGUREPRESS_ONLY and engine == "original":
                    continue
                values = sample(engine, fmt, args, Path(directory), scene)
                measurements[engine] = {phase: summary(observations) for phase, observations in values.items()}
                print(json.dumps({"format": fmt, "engine": engine, "n_cold": args.cold, "n_warm": args.warm,
                                  **measurements[engine]}), flush=True)
            if set(measurements) == {"original", "figurepress"}:
                speedups = {phase: round(measurements["original"][phase]["p50_ms"] / measurements["figurepress"][phase]["p50_ms"], 2)
                            for phase in ("cold", "warm")}
                print(json.dumps({"format": fmt, "p50_speedup": speedups}), flush=True)
                if fmt in PREVIEW_FORMATS:
                    from PIL import Image, ImageChops, ImageStat
                    old, new = (Path(directory) / f"{e}-{fmt}-warm{args.warm - 1}.png" for e in ("original", "figurepress"))
                    with Image.open(old) as before, Image.open(new) as after:
                        diff = ImageChops.difference(before.convert("RGB"), after.convert("RGB"))
                        largest_channel = ImageChops.lighter(ImageChops.lighter(*diff.split()[:2]), diff.getchannel("B"))
                        changed = sum(largest_channel.histogram()[33:]) / (diff.width * diff.height)
                        print(json.dumps({"preview_mean_abs_channel_diff_0_to_255": statistics.mean(ImageStat.Stat(diff).mean),
                                          "preview_fraction_pixels_any_channel_diff_over_32": changed}))


if __name__ == "__main__":
    main()
