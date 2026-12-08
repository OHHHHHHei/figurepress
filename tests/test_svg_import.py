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

    def test_unsupported_visible_content_is_reported(self):
        for xml, expected in [('<style>text{fill:red}</style>', 'style'), ('<path d="M 0 0 C 1 2 3 4 5 6"/>', 'path'),
                              ('<text style="fill:red">hi</text>', 'style'), ('<g transform="rotate(80)"/>', 'transform'),
                              ('<line marker-end="url(#missing)" />', 'marker'), ('<rect fill="url(#grad)"/>', 'color')]:
            with self.subTest(xml=xml), self.assertRaisesRegex(ValueError, expected):
                read_svg(f'<svg width="120" height="120">{xml}</svg>')


if __name__ == '__main__':
    unittest.main()
