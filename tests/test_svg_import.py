import io
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
import xml.etree.ElementTree as ET
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'plugin' / 'figurepress'))
from pptx_export import pptx_bytes
from scene import normalize
from svg_import import scene_from_svg
from vector_export import svg_bytes


def read_svg(xml):
    with TemporaryDirectory() as folder:
        path = Path(folder) / 'source.svg'
        path.write_text(xml, encoding='utf-8')
        return normalize(scene_from_svg(path))


class SvgReferenceTest(unittest.TestCase):
    def test_sample_produces_editable_text_and_both_ends_of_each_arrow(self):
        ref = ROOT / 'examples' / 'reference.svg'
        scene = normalize(scene_from_svg(ref))
        items = {item['id']: item for item in scene['items']}
        self.assertEqual(len(items), 10)
        self.assertEqual(items['check']['kind'], 'diamond')
        self.assertEqual(items['observe']['from'], 'station')
        self.assertEqual(items['observe']['to'], 'check')
        self.assertEqual(items['publish']['toSide'], 'left')
        self.assertTrue(items['publish']['arrow'])
        with ZipFile(io.BytesIO(pptx_bytes(scene))) as archive:
            slide = ET.fromstring(archive.read('ppt/slides/slide1.xml'))
            self.assertEqual(len(slide.findall('.//{*}stCxn')), 2)
            self.assertEqual(len(slide.findall('.//{*}endCxn')), 2)
            texts = [r.text for r in slide.findall('.//{*}t')]
            self.assertEqual(texts, [x['text'] for x in scene['items'] if x['kind'] == 'text'])
        reimport = read_svg(svg_bytes(scene).decode())
        self.assertEqual([s['text'] for s in reimport['items'] if s['kind'] == 'text'], texts)
        self.assertEqual(sum(s.get('arrow', False) for s in reimport['items']), 2)

    def test_viewbox_inheritance_geometry_order_and_cardinal_tolerance(self):
        scene = read_svg('''<svg width="400" height="300" viewBox="-10 0 200 100" font-size="9">
            <g transform="translate(5,5)" stroke="#345" stroke-width="1.5" fill="#abc">
            <circle id="sensor" cx="20" cy="10" r="4"/>
            <line id="lead" x1="24.1" y1="10" x2="50" y2="8"/>
            <ellipse rx="6" ry="4" cx="50" cy="30"/>
            <polygon points="0,0 0,3 5,8"/><polyline fill="none" points="0,20 8,12 3,30"/>
            </g><text x="40" y="36" text-anchor="end">Read &amp; report</text></svg>''')
        sensor, lead, ellipse, polygon, polyline, label = scene['items']
        self.assertEqual((sensor['x'], sensor['y'], sensor['w'], sensor['h']), (62, 72, 16, 16))
        self.assertEqual((sensor['fill'], sensor['stroke'], sensor['strokeWidth']), ('#AABBCC', '#334455', 3))
        self.assertEqual((lead['from'], lead['fromSide']), ('sensor', 'right'))
        self.assertNotIn('to', lead)
        self.assertEqual((lead['x2'], lead['y2']), (130, 76))
        self.assertEqual((ellipse['w'], ellipse['h']), (24, 16))
        self.assertTrue(polygon['closed'])
        self.assertFalse(polyline['closed'])
        self.assertEqual((label['align'], label['text'], label['fontSize']), ('right', 'Read & report', 18))
        self.assertAlmostEqual(label['x']+label['w']-4, 100)

    def test_rotated_label_stays_with_shape_in_new_and_legacy_exports(self):
        scene = normalize(dict(width=200, height=120, items=[
            dict(id='node', kind='roundRect', x=40, y=30, w=80, h=30, rotation=25,
                 runs=[{'text': 'P'}, {'text': 'i', 'script': 'sub'}])]))
        exported = svg_bytes(scene).decode()
        legacy = '''<svg width="200" height="120">
            <g id="n-node" data-figurepress-kind="roundRect"><g transform="rotate(25 80 45)">
            <rect x="40" y="30" width="80" height="30" rx="5"/>
            <text x="80" y="45">Pi</text></g></g></svg>'''
        for xml in (exported, legacy):
            item, = read_svg(xml)['items']
            self.assertEqual((item['id'], item['kind'], item['text']), ('node', 'roundRect', 'Pi'))
            self.assertEqual((item['x'], item['y'], item['w'], item['h'], item['rotation']), (40, 30, 80, 30, 25))
        self.assertEqual(read_svg(exported)['items'][0]['runs'], scene['items'][0]['runs'])

    def test_rotation_respects_translated_pivot_and_ports(self):
        scene = read_svg('''<svg width="200" height="120"><g transform="translate(20,10)">
            <g transform="rotate(90 40 40)">
            <rect id="box" x="30" y="30" width="40" height="20"/>
            <line x1="70" y1="40" x2="90" y2="40"/></g></g></svg>''')
        box, line = scene['items']
        self.assertEqual((box['x'], box['y'], box['rotation']), (40, 50, 90))
        self.assertEqual((line['from'], line['fromSide']), ('box', 'right'))
        self.assertAlmostEqual(line['x2'], 60)
        self.assertAlmostEqual(line['y2'], 100)

    def test_unsupported_visible_content_is_reported(self):
        for xml, expected in [('<style>text{fill:red}</style>', 'style'), ('<path d="M 0 0 C 1 2 3 4 5 6"/>', 'path'),
                              ('<text style="fill:red">hi</text>', 'style'), ('<g transform="skewX(80)"/>', 'transform'),
                              ('<line marker-end="url(#missing)" />', 'marker'), ('<rect fill="url(#grad)"/>', 'color')]:
            with self.subTest(xml=xml), self.assertRaisesRegex(ValueError, expected):
                read_svg(f'<svg width="120" height="120">{xml}</svg>')


if __name__ == '__main__':
    unittest.main()
