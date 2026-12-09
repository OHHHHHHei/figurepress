import io
from pathlib import Path
import sys
import unittest
import xml.etree.ElementTree as ET
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'plugin' / 'figurepress'))
from pptx_export import pptx_bytes
from render import _outside_canvas
from scene import normalize
from vector_export import drawio_bytes, svg_bytes


def example():
    return {'width': 240, 'height': 150, 'items': [
        {'id': 'A', 'kind': 'ellipse', 'x': 20, 'y': 20, 'w': 40, 'h': 40},
        {'id': 'B', 'kind': 'ellipse', 'x': 180, 'y': 20, 'w': 40, 'h': 40},
        {'id': 'back', 'kind': 'line', 'from': 'B', 'to': 'A', 'fromSide': 'bottom',
         'toSide': 'bottom', 'control': [120, 130], 'arrow': True, 'strokeWidth': 2},
        {'id': 'route', 'kind': 'line', 'x1': 30, 'y1': 120, 'to': 'B',
         'via': [[110, 120], [200, 120]], 'arrow': True, 'dashed': True, 'strokeWidth': 2},
        {'id': 'direct', 'kind': 'line', 'from': 'A', 'to': 'B', 'dashed': True}]}


class RoutedEdgesTests(unittest.TestCase):
    def test_attachment_direction_and_curve_bounds(self):
        raw = example()
        scene = normalize(raw)
        back, route = scene['items'][2:4]
        self.assertEqual((back['x1'], back['y1'], back['x2'], back['y2']), (200, 60, 40, 60))
        self.assertEqual((route['toSide'], route['x2'], route['y2']), ('bottom', 200, 60))
        raw['items'][2]['control'][1] = 220  # Control is outside, but curve peaks at y=140.
        self.assertEqual(_outside_canvas(normalize(raw)), [])
        raw['items'][2]['control'][1] = 260
        raw['items'][3]['via'][1][0] = 250
        self.assertEqual(_outside_canvas(normalize(raw)), ['back', 'route'])

    def test_rejects_ambiguous_routes_and_invalid_positions(self):
        for fields in ({'via': [[0, 0]], 'control': [20, 25]}, {'control': [1]}, {'via': []},
                       {'via': [[1, float('inf')]]}, {'dashed': 'yes'}):
            raw = example()
            raw['items'][-1].update(fields)
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                normalize(raw)

    def test_svg_and_drawio_keep_geometry_and_terminals(self):
        scene = normalize(example())
        svg = ET.fromstring(svg_bytes(scene))
        path = svg.find(".//{*}g[@id='n-back']/{*}path")
        self.assertEqual(path.get('d'), 'M 200 60 Q 120 130 40 60')
        self.assertTrue(path.get('marker-end'))
        routed = svg.find(".//{*}g[@id='n-route']/{*}polyline")
        self.assertEqual(routed.get('points'), '30,120 110,120 200,120 200,60')
        self.assertEqual(routed.get('stroke-dasharray'), '6 6')
        cells = {c.get('id'): c for c in ET.fromstring(drawio_bytes(scene)).iter('mxCell')}
        back, route = cells['n-back'], cells['n-route']
        self.assertEqual((back.get('source'), back.get('target')), ('n-B', 'n-A'))
        self.assertIn('curved=1;', back.get('style'))
        self.assertEqual(back.find('mxGeometry/Array/mxPoint').attrib, {'x': '120', 'y': '130'})
        self.assertEqual(route.get('target'), 'n-B')
        self.assertEqual(route.find("mxGeometry/mxPoint[@as='sourcePoint']").get('y'), '120')
        self.assertEqual([p.get('x') for p in route.findall('mxGeometry/Array/mxPoint')], ['110', '200'])
        self.assertIn('dashed=1;', route.get('style'))

    def test_pptx_preserves_path_shape_arrow_and_dash(self):
        with ZipFile(io.BytesIO(pptx_bytes(normalize(example())))) as archive:
            slide = ET.fromstring(archive.read('ppt/slides/slide1.xml'))
        native = {el.find('.//{*}cNvPr').get('name'): el for el in slide.findall('.//{*}spTree/*')
                  if el.tag.endswith(('}sp', '}cxnSp'))}
        direct = native['direct']
        self.assertTrue(direct.tag.endswith('}cxnSp'))
        self.assertIsNotNone(direct.find('.//{*}stCxn'))
        self.assertIsNotNone(direct.find('.//{*}endCxn'))
        self.assertIsNotNone(direct.find('.//{*}prstDash'))
        back = native['back']
        self.assertTrue(back.tag.endswith('}sp'))
        self.assertEqual(back.find('.//{*}off').attrib, {'x': str(40*9525), 'y': str(60*9525)})
        self.assertEqual(back.find('.//{*}ext').attrib, {'cx': str(160*9525), 'cy': str(70*9525)})
        self.assertEqual([pt.attrib for pt in back.findall('.//{*}quadBezTo/{*}pt')],
                         [{'x': str(80*9525), 'y': str(70*9525)}, {'x': '0', 'y': '0'}])
        self.assertEqual(back.find('.//{*}tailEnd').get('type'), 'triangle')
        self.assertEqual(len(native['route'].findall('.//{*}lnTo')), 3)
        self.assertEqual(native['route'].find('.//{*}prstDash').get('val'), 'dash')


if __name__ == '__main__':
    unittest.main()
