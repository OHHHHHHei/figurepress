import base64
from pathlib import Path
import sys
import unittest
from urllib.parse import unquote
from xml.etree import ElementTree as ET
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "plugin" / "figurepress"))
from vector_export import drawio_bytes, svg_bytes


SVG = "{http://www.w3.org/2000/svg}"
XLINK = "{http://www.w3.org/1999/xlink}"
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=")


def scene():
    style = {"x": 0, "y": 0, "w": 78, "h": 30, "fill": "#F4FAFC", "stroke": "#0B304A", "strokeWidth": 1.5,
             "textColor": "#000011", "fontSize": 12, "fontFamily": 'A&B "Light"', "bold": False,
             "align": "center", "text": ""}
    items = [
        {"id": "edge", "kind": "line", "from": "1", "fromSide": "right", "to": "a&b", "toSide": "left",
         "x1": 78, "y1": 15, "x2": 138, "y2": 15, "arrow": True},
        {"id": "1", "kind": "roundRect", "text": 'μ < 2 &\n"β"'},
        {"id": "a&b", "kind": "diamond", "x": 138, "text": "Energy"},
        {"id": "bent", "kind": "polyline", "points": [(0, 40), (12, 48), (55, 40)], "arrow": False, "closed": False},
        {"id": "area", "kind": "polyline", "points": [(60, 40), (84, 90), (50, 71)], "arrow": False, "closed": True},
        {"id": "table", "kind": "table", "rows": [["A", "2.5"], ["B", "0"]], "y": 100, "w": 110, "h": 32},
        {"id": "chart", "kind": "chart", "labels": ["A", "B"], "values": [2.5, 0], "text": "Mean",
         "x": 118, "y": 48, "w": 100, "h": 85, "fill": "#338899"},
        {"id": "bmp", "kind": "image", "mime": "image/png", "data": PNG, "x": 96, "y": 62, "w": 12, "h": 12},
    ]
    return {"width": 236, "height": 150, "background": "#FFFFFF", "items": [{**style, **item} for item in items]}


def style_of(cell):
    return dict(pair.split("=", 1) for pair in cell.get("style").split(";") if "=" in pair)


class VectorExportTests(unittest.TestCase):
    def setUp(self):
        self.scene = scene()
        self.root = ET.fromstring(drawio_bytes(self.scene)).find("diagram/mxGraphModel/root")
        self.cells = {cell.get("id"): cell for cell in self.root}
        self.svg = ET.fromstring(svg_bytes(self.scene))

    def test_connected_objects_move_together_and_labels_round_trip(self):
        edge = self.cells["n-edge"]
        self.assertEqual((edge.get("source"), edge.get("target")), ("n-1", "n-a&b"))
        self.assertEqual([style_of(edge)[k] for k in ("exitX", "exitY", "entryX", "entryY")], ["1", "0.5", "0", "0.5"])
        self.assertEqual(style_of(edge)["endArrow"], "block")
        self.assertEqual(self.cells["n-1"].get("value"), 'μ < 2 &\n"β"')
        self.assertEqual(style_of(self.cells["n-1"])["fontFamily"], 'A&B "Light"')
        self.assertEqual([s.text for s in self.svg.findall(f"{SVG}g[@id='n-1']/{SVG}text/{SVG}tspan")], ['μ < 2 &', '"β"'])
        self.assertEqual(self.svg.find(f"{SVG}g[@id='n-edge']/{SVG}line").get("marker-end"), "url(#a-0B304A)")
        expected = ["n-" + item["id"] for item in self.scene["items"]]
        self.assertEqual([c.get("id") for c in self.root if c.get("parent") == "1"], expected)
        self.assertEqual([g.get("id") for g in self.svg.findall(f"{SVG}g")], expected)

    def test_grouped_chart_and_table_expose_data_as_editable_cells(self):
        table = [c for c in self.root if c.get("parent") == "n-table"]
        self.assertEqual([c.get("value") for c in table], ["A", "2.5", "B", "0"])
        self.assertEqual([c.find("mxGeometry").get("x") for c in table], ["0", "55", "0", "55"])
        self.assertEqual(self.cells["p-value-0-chart"].get("value"), "2.5")
        self.assertEqual(self.cells["p-label-1-chart"].get("value"), "B")
        self.assertGreater(float(self.cells["p-bar-0-chart"].find("mxGeometry").get("height")), 0)
        self.assertEqual(self.cells["p-bar-1-chart"].find("mxGeometry").get("height"), "0")
        axes = self.cells["p-axes-chart"]
        self.assertEqual(axes.get("edge"), "1")
        self.assertIsNotNone(axes.find("mxGeometry/Array/mxPoint"))
        graph = self.svg.find(f"{SVG}g[@id='n-chart']/{SVG}g")
        self.assertEqual(graph.get("transform"), "translate(118 48)")
        self.assertEqual([t.text for t in graph.findall(f"{SVG}text/{SVG}tspan")], ["Mean", "2.5", "A", "0", "B"])
        self.assertEqual(len(graph.findall(f"{SVG}rect")), 2)

    def test_paths_and_image_remain_individual_objects(self):
        bend = self.cells["n-bent"].find("mxGeometry/Array/mxPoint")
        self.assertEqual((bend.get("x"), bend.get("y")), ("12", "48"))
        shape = style_of(self.cells["n-area"])["shape"]
        stencil = ET.fromstring(unquote(zlib.decompress(base64.b64decode(shape[8:-1]), -15).decode()))
        path = stencil.find("foreground/path")
        self.assertEqual([node.tag for node in path], ["move", "line", "line", "close"])
        self.assertIsNotNone(stencil.find("foreground/fillstroke"))
        self.assertEqual(self.svg.find(f"{SVG}g[@id='n-area']/{SVG}polygon").get("points"), "60,40 84,90 50,71")
        image = style_of(self.cells["n-bmp"])["image"]
        self.assertEqual(base64.b64decode(image.removeprefix("data:image/png,")), PNG)
        self.assertEqual(self.svg.find(f"{SVG}g[@id='n-bmp']/{SVG}image").get(XLINK + "href").split(",")[1], image.split(",")[1])


if __name__ == "__main__":
    unittest.main()
