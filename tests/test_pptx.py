import base64
from io import BytesIO
from pathlib import Path
import posixpath
import sys
import unittest
import xml.etree.ElementTree as ET
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'plugin' / 'figurepress'))
from pptx_export import pptx_bytes


N = {
    'p': 'http://schemas.openxmlformats.org/presentationml/2006/main',
    'a': 'http://schemas.openxmlformats.org/drawingml/2006/main',
    'c': 'http://schemas.openxmlformats.org/drawingml/2006/chart',
    'r': 'http://schemas.openxmlformats.org/officeDocument/2006/relationships',
    's': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main',
}
PNG = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAIAAAD91JpzAAAAEklEQVR4nGM0905hYGBgYgADAArFAOr0RhdMAAAAAElFTkSuQmCC')


def sample():
    def item(ident, kind, **fields):
        base = dict(x=0, y=0, w=100, h=60, stroke='#183545', fill='#DAEFED', strokeWidth=2,
                    text='', textColor='#182B33', fontSize=18, fontFamily='Arial', bold=False, align='center')
        return dict(base, id=ident, kind=kind) | fields

    return dict(width=800, height=400, background='#FFFFFF', items=[
        item('link', 'line', x1=560, y1=60, x2=240, y2=60, arrow=True,
             to='right"&', toSide='right', fromSide='left', **{'from': 'left'}),
        item('right"&', 'roundRect', x=40, y=30, w=200, text='A: 中文\nTrial & control'),
        item('left', 'ellipse', x=560, y=20, w=200, h=80, text='B'),
        item('table', 'table', x=20, y=155, w=210, h=110, rows=[['Run', 'Speed'], ['A', '12']]),
        item('chart', 'chart', x=420, y=130, w=360, h=250, fill='#338E94', text='Readings',
             labels=['Group A', 'Group <B>'], values=[12.25, 28]),
        item('triangle', 'polyline', points=[[250, 285], [305, 220], [330, 300]], arrow=False, closed=True),
        item('picture', 'image', x=300, y=150, w=45, h=45, data=PNG, mime='image/png'),
    ])


class PowerPointTest(unittest.TestCase):
    def setUp(self):
        self.deck = ZipFile(BytesIO(pptx_bytes(sample())))
        self.addCleanup(self.deck.close)
        self.slide = ET.fromstring(self.deck.read('ppt/slides/slide1.xml'))

    def test_z_order_attached_connector_and_native_objects(self):
        tree = self.slide.find('.//p:spTree', N)
        objects = list(tree)[2:]
        names = [obj.find('.//p:cNvPr', N).get('name') for obj in objects]
        self.assertEqual(names, [item['id'] for item in sample()['items']])
        ids = {item.find('.//p:cNvPr', N).get('name'): item.find('.//p:cNvPr', N).get('id') for item in objects}
        line = objects[0]
        self.assertEqual(line.find('.//a:stCxn', N).attrib, dict(id=ids['left'], idx='2'))
        self.assertEqual(line.find('.//a:endCxn', N).attrib, dict(id=ids['right"&'], idx='3'))
        self.assertEqual(line.find('.//a:tailEnd', N).get('type'), 'triangle')
        self.assertEqual(line.find('.//a:xfrm', N).get('flipH'), '1')
        self.assertEqual([elem.text for elem in objects[1].findall('.//a:t', N)], ['A: 中文', 'Trial & control'])
        self.assertEqual([elem.text for elem in tree.findall('.//a:tc/a:txBody//a:t', N)], ['Run', 'Speed', 'A', '12'])
        self.assertIsNotNone(tree.find('.//a:custGeom/a:pathLst/a:path/a:close', N))
        self.assertEqual(len(tree.findall('p:pic', N)), 1)
        self.assertEqual(self.deck.read('ppt/media/image8.png'), PNG)

    def test_chart_caches_match_editable_workbook_and_all_targets_exist(self):
        for name in self.deck.namelist():
            if not name.endswith('.rels'):
                continue
            folder = posixpath.dirname(posixpath.dirname(name))
            for rel in ET.fromstring(self.deck.read(name)):
                target = posixpath.normpath(posixpath.join(folder, rel.get('Target')))
                self.assertIn(target, self.deck.namelist())
        chart = ET.fromstring(self.deck.read('ppt/charts/chart6.xml'))
        self.assertEqual(chart.find('.//c:numRef/c:f', N).text, 'Data!$B$2:$B$3')
        cached_values = [float(pt.text) for pt in chart.findall('.//c:numCache/c:pt/c:v', N)]
        cached_names = [pt.text for pt in chart.findall('.//c:strCache/c:pt/c:v', N)]
        with ZipFile(BytesIO(self.deck.read('ppt/embeddings/data6.xlsx'))) as workbook:
            data = ET.fromstring(workbook.read('xl/worksheets/sheet1.xml'))
        rows = data.findall('.//s:row', N)[1:]
        self.assertEqual(cached_names, [r.find('s:c/s:is/s:t', N).text for r in rows])
        self.assertEqual(cached_values, [float(r.find('s:c/s:v', N).text) for r in rows])
        self.assertEqual(cached_values, sample()['items'][4]['values'])

    def test_physical_slide_dimensions(self):
        pres = ET.fromstring(self.deck.read('ppt/presentation.xml'))
        self.assertEqual(pres.find('p:sldSz', N).attrib, dict(cx=str(800*9525), cy=str(400*9525)))
        with self.assertRaisesRegex(ValueError, '96..5376'):
            pptx_bytes(dict(sample(), width=80))


if __name__ == '__main__':
    unittest.main()
