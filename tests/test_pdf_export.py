from importlib.util import find_spec
from io import BytesIO
import json
from pathlib import Path
from shutil import which
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'plugin' / 'figurepress'))
from pdf_export import pdf_from_svg
from scene import normalize
from vector_export import svg_bytes


@unittest.skipUnless(find_spec('cairosvg'), 'optional CairoSVG renderer')
class PdfExportTest(unittest.TestCase):
    @unittest.skipUnless(which('pdftoppm') and which('pdftotext'), 'Poppler utilities')
    def test_fallback_matches_the_rendered_glyph_and_keeps_searchable_text(self):
        from pdf_fonts import resolve

        replacements = [(char, resolve(char, 'Arial')) for char in '站ℒ∑']
        matches = [(char, family) for char, family in replacements if family and family != 'Arial']
        if not matches:
            self.skipTest('no alternate font for this sample')
        for char, family in matches:
            def render(font):
                obj = dict(id='symbol', kind='text', x=5, y=5, w=100, h=100,
                           fontSize=48, text=char, fontFamily=font)
                return pdf_from_svg(svg_bytes(normalize(dict(width=110, height=110, items=[obj]))))

            def pixels(pdf):
                return subprocess.check_output(['pdftoppm', '-r', '96', '-gray', '-singlefile', '-'], input=pdf)

            pdf = render('Arial')
            self.assertEqual(pixels(pdf), pixels(render(family)))
            self.assertIn(char, subprocess.check_output(['pdftotext', '-', '-'], input=pdf).decode())

    @unittest.skipUnless(which('pdfinfo') and which('pdfimages') and which('pdftotext'), 'Poppler utilities')
    def test_rainfall_page_keeps_its_dimensions_vector_shapes_and_searchable_data(self):
        figure = json.loads((ROOT / 'examples/rainfall.json').read_text(encoding='utf-8'))
        pdf = pdf_from_svg(svg_bytes(normalize(figure)))
        info = subprocess.check_output(['pdfinfo', '-'], input=pdf).decode()
        self.assertRegex(info, r'Pages:\s+1\b')
        self.assertRegex(info, r'Page size:\s+750 x 390 pts')
        text = subprocess.check_output(['pdftotext', '-enc', 'UTF-8', '-', '-'], input=pdf).decode()
        for label in ('6.2', '9.1', '4.8'):
            self.assertIn(label, text)
        if sys.platform == 'darwin':  # The example explicitly requests macOS's PingFang SC.
            self.assertIn('降水观测与周累计雨量', text)
        images = subprocess.check_output(['pdfimages', '-list', '-'], input=pdf).decode()
        self.assertFalse(any(line.lstrip()[:1].isdigit() for line in images.splitlines()))

    @unittest.skipUnless(which('pdftoppm'), 'Poppler renderer')
    def test_arrowhead_and_embedded_photograph_are_present_at_their_scene_positions(self):
        from PIL import Image

        with TemporaryDirectory() as folder:
            for ext in ('png', 'jpg'):
                with self.subTest(ext=ext):
                    photo = Path(folder) / f'field.{ext}'
                    Image.new('RGB', (8, 8), '#e63521').save(photo)
                    items = [{'id': 'arrow', 'kind': 'line', 'x1': 10, 'y1': 40, 'x2': 80, 'y2': 40,
                              'stroke': '#000000', 'strokeWidth': 2, 'arrow': True},
                             {'id': 'photo', 'kind': 'image', 'x': 100, 'y': 20, 'w': 50, 'h': 40,
                              'src': str(photo)}]
                    pdf = pdf_from_svg(svg_bytes(normalize({'width': 200, 'height': 96, 'items': items})))
                    png = subprocess.check_output(['pdftoppm', '-r', '96', '-singlefile', '-png', '-'], input=pdf)
                    with Image.open(BytesIO(png)) as page:
                        self.assertEqual(page.size, (200, 96))
                        self.assertLess(max(page.getpixel((71, 38))), 40)  # Inside arrowhead, above shaft.
                        self.assertGreater(min(page.getpixel((47, 38))), 230)
                        r, g, b = page.getpixel((125, 40))
                        self.assertGreater(r, 205)
                        self.assertLess(max(g, b), 80)
