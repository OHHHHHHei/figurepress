from importlib.util import find_spec
from io import BytesIO
from pathlib import Path
from shutil import which
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
import xml.etree.ElementTree as ET
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'plugin' / 'figurepress'))
from drawio_edit import inspect_diagram
from pdf_export import pdf_from_svg
from png_export import png_from_svg
from pptx_export import pptx_bytes
from scene import normalize
from vector_export import drawio_bytes, svg_bytes


NS = {'s': 'http://www.w3.org/2000/svg', 'p': 'http://schemas.openxmlformats.org/presentationml/2006/main',
      'a': 'http://schemas.openxmlformats.org/drawingml/2006/main'}
RUNS = [{'text': 'π̂'}, {'text': 'rep', 'script': 'sub', 'italic': False},
        {'text': ' < ℒ & '}, {'text': 'g', 'script': 'super'}]


def label(**values):
    return {'kind': 'text', 'id': 'label', 'x': 0, 'y': 0, 'w': 180, 'h': 50, **values}


class MathLabelTest(unittest.TestCase):
    def test_run_text_and_italic_inheritance(self):
        text = ''.join(run['text'] for run in RUNS)
        for kind in ('text', 'rect', 'roundRect', 'ellipse', 'diamond'):
            with self.subTest(kind=kind):
                item = normalize({'width': 180, 'height': 50, 'defaults': {'italic': True},
                                  'items': [label(kind=kind, runs=RUNS, text=text)]})['items'][0]
                self.assertEqual(item['text'], text)
                self.assertEqual([run['italic'] for run in item['runs']], [True, False, True, True])
        for invalid in ({'runs': RUNS, 'text': 'different'}, {'runs': []}, {'runs': [{'text': 'two\nlines'}]},
                        {'runs': [{'text': 'x', 'script': 'anything'}]}, {'italic': 1}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                normalize({'width': 180, 'height': 50, 'items': [label(**invalid)]})

    def test_drawio_svg_and_pptx_keep_one_editable_formula(self):
        scene = normalize({'width': 180, 'height': 100, 'items': [label(kind='ellipse', italic=True, runs=RUNS)]})
        parts = [run['text'] for run in RUNS]
        drawio = drawio_bytes(scene)
        cells = ET.fromstring(drawio).findall('.//mxCell[@vertex="1"]')
        self.assertEqual(len(cells), 1)
        html = ET.fromstring(cells[0].get('value'))
        self.assertEqual(''.join(html.itertext()), ''.join(parts))
        self.assertEqual(html.find('sub').text, 'rep')
        self.assertEqual(html.find('sup/i').text, 'g')
        self.assertIsNone(html.find('sub/i'))
        with TemporaryDirectory() as folder:
            file = Path(folder) / 'formula.drawio'
            file.write_bytes(drawio)
            self.assertEqual(inspect_diagram(file)['cells'][0]['label'], ''.join(parts))

        texts = ET.fromstring(svg_bytes(scene)).findall('.//s:text', NS)
        self.assertEqual(len(texts), 1)
        spans = texts[0].findall('s:tspan', NS)
        self.assertEqual([span.text for span in spans], parts)
        self.assertEqual([span.get('font-style') for span in spans], ['italic', 'normal', 'italic', 'italic'])
        shift = 0
        baselines = []
        for span in spans:
            shift += float(span.get('dy', 0))
            baselines.append(shift)
        self.assertGreater(baselines[1], 0)
        self.assertEqual(baselines[2], 0)
        self.assertLess(baselines[3], 0)

        with ZipFile(BytesIO(pptx_bytes(scene))) as archive:
            slide = ET.fromstring(archive.read('ppt/slides/slide1.xml'))
        self.assertEqual(len(slide.findall('.//p:sp', NS)), 1)
        runs = slide.findall('.//p:sp/p:txBody/a:p/a:r', NS)
        self.assertEqual([run.find('a:t', NS).text for run in runs], parts)
        styles = [run.find('a:rPr', NS) for run in runs]
        self.assertEqual([style.get('i', '0') for style in styles], ['1', '0', '1', '1'])
        self.assertEqual([style.get('baseline') for style in styles], [None, '-25000', None, '30000'])

    @unittest.skipUnless(find_spec('PIL') and find_spec('cairosvg') and which('pdftoppm'), 'CairoSVG, Pillow and Poppler')
    def test_text_anchors_and_script_height_in_rendered_output(self):
        from PIL import Image

        runs = [{'text': 'P'}, {'text': 'base', 'script': 'sub'}, {'text': ' + H'}, {'text': '1', 'script': 'super'}]
        items = [label(id=align, align=align, x=i*180, runs=runs) for i, align in enumerate(('left', 'center', 'right'))]
        for i, style in enumerate(({}, {'script': 'super'}, {'script': 'sub'})):
            items.append(label(id=f'height-{i}', x=i*180, y=55, runs=[{'text': 'H', **style}]))
        svg = svg_bytes(normalize({'width': 540, 'height': 110, 'defaults': {'fontSize': 32}, 'items': items}))
        pdf = pdf_from_svg(svg)
        raster = subprocess.check_output(['pdftoppm', '-r', '96', '-singlefile', '-png', '-'], input=pdf)
        images = {'PDF': raster}
        if find_spec('resvg'):
            images['PNG'] = png_from_svg(svg)
        for format_name, data in images.items():
            with self.subTest(format=format_name), Image.open(BytesIO(data)) as page:
                ink = page.convert('L').point(lambda value: 255 if value < 160 else 0)
                l, c, r = [ink.crop((i*180, 0, (i+1)*180, 50)).getbbox() for i in range(3)]
                self.assertTrue(all((l, c, r)), 'All three aligned labels must render')
                self.assertAlmostEqual(l[0], 4, delta=5)
                self.assertAlmostEqual((c[0] + c[2])/2, 90, delta=5)
                self.assertAlmostEqual(r[2], 176, delta=5)
                normal, sup, sub = [ink.crop((i*180, 55, (i+1)*180, 110)).getbbox() for i in range(3)]
                self.assertTrue(all((normal, sup, sub)), 'The plain label and both scripts must render')
                self.assertLess(sup[1], normal[1])
                self.assertGreater(sub[3], normal[3])


if __name__ == '__main__':
    unittest.main()
