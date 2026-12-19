"""Round trips through the same entry points exposed to MCP."""

from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from xml.etree import ElementTree as ET
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'plugin' / 'figurepress'))
from document_view import crop_area, document_view
from render import render_figure
from server import call_tool


def graph():
    return {'kind': 'graph', 'id': 'g', 'nodes': ['Encoder', 'Fusion'],
            'edges': [[1, 2], {'from': 2, 'to': 1, 'control': [56, 105], 'fromSide': 'bottom', 'toSide': 'bottom'},
                      {'from': 1, 'to': 2, 'fromSide': 'top', 'toSide': 'top', 'via': [[20, -12], [92, -12]]}]}


class DocumentToolsTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        group = dict(kind='group', id='module', x=50, y=40, native=True, items=[graph()])
        self.scene = dict(width=460, height=250, items=[group])
        self.files = render_figure(self.scene, self.root/'sample', ['pptx', 'drawio'])['files']

    def test_compact_selection_and_native_groups(self):
        for fmt, collection in [('pptx', 'shapes'), ('drawio', 'cells')]:
            source = self.files[fmt]
            name = 'inspect_' + fmt
            all_items = call_tool(name, dict(source=source))[collection]
            group = next(i for i in all_items if i.get('kind', i.get('class')) == 'group')
            one = call_tool(name, dict(source=source, query='eNCoD', fields=['id', 'parent']))[collection]
            self.assertEqual(len(one), 1)
            self.assertEqual(one[0]['parent'], group['id'])
            rows = call_tool(name, dict(source=source, ids=[one[0]['id']], fields=['label', 'id'], compact=True))
            self.assertEqual(rows['columns'], ['label', 'id'])
            self.assertEqual(rows[collection], [['Encoder', one[0]['id']]])
            view = document_view(source)
            self.assertEqual(crop_area(view, None, [one[0]['id']], 0), (50, 40, 90, 80))
            self.assertEqual(crop_area(view, [-1, 0, 10, 20], None, 0), (0, 0, 9, 20))
            with self.assertRaises(ValueError):
                crop_area(view, None, ['absent'], None)

    def test_nested_native_groups_and_repeats(self):
        nested = dict(kind='repeat', id='copy', native=True, count=2, dx=180, items=self.scene['items'])
        outputs = render_figure(dict(self.scene, items=[nested]), self.root/'nested', ['drawio', 'pptx'])['files']
        for file in outputs.values():
            items = document_view(file)['items']
            self.assertEqual(sum(i['kind'] == 'group' for i in items), 4)
            self.assertEqual([i['x'] for i in items if i.get('text') == 'Encoder'], [50, 230])

    def test_curve_and_bends_follow_on_subsequent_edits(self):
        src = self.files['pptx']
        objects = call_tool('inspect_pptx', {'source': src})['shapes']
        a, b = [s for s in objects if s['kind'] == 'ellipse']
        straight, curve, bends = [s for s in objects if 'target' in s]
        self.assertEqual(curve['source'], b['id'])
        out = str(self.root/'updated.pptx')
        result = call_tool('edit_pptx', dict(source=src, output=out, changes=[{'id': b['id'], 'x': 92}]))
        self.assertEqual(result['adjusted_connectors'], [straight['id'], curve['id'], bends['id']])
        edits = call_tool('inspect_pptx', dict(source=out, ids=[curve['id'], bends['id']]))['shapes']
        self.assertEqual(edits[0]['geometry']['sourcePoint'][0], 112)
        self.assertEqual(edits[0]['geometry']['control'][0], 66)
        self.assertEqual(edits[1]['geometry']['via'][-1][0], 112)
        call_tool('edit_pptx', dict(source=out, output=out, changes=[{'id': a['id'], 'x': 10}]))
        self.assertFalse(call_tool('validate_figure', dict(source=out, checks=['detached_endpoint']))['issues'])

    def test_external_curve_tracks_moving_group(self):
        edge = {'kind': 'line', 'id': 'outer', 'from': 'module-g-2', 'fromSide': 'right',
                'x2': 400, 'y2': 125, 'control': [300, 30]}
        scene = dict(self.scene, items=[*self.scene['items'], edge])
        file = render_figure(scene, self.root/'outer', ['pptx'])['files']['pptx']
        group = call_tool('inspect_pptx', dict(source=file))['shapes'][0]
        call_tool('edit_pptx', dict(source=file, output=file, changes=[{'id': group['id'], 'x': 70}]))
        shape = call_tool('inspect_pptx', dict(source=file, query='outer'))['shapes'][0]
        self.assertEqual(shape['geometry']['sourcePoint'], [182, 60])

    def test_multi_page_drawio_and_failed_batch(self):
        source = self.files['drawio']
        doc = ET.parse(source)
        clone = ET.fromstring(ET.tostring(doc.getroot()[0]))
        clone.attrib.update(name='Second', id='second')
        doc.getroot().append(clone)
        doc.write(source, encoding='utf-8')
        changes = [dict(id='n-module-g-1', label='One'), dict(page='Second', id='n-module-g-1', label='Two')]
        call_tool('edit_drawio', dict(source=source, output=source, changes=changes))
        with self.assertRaises(ValueError):
            call_tool('edit_drawio', dict(source=source, output=source, changes=[dict(changes[0], label='Oops'),
                                                                               dict(changes[1], id='missing')]))
        for page, value in [('Figure', 'One'), ('Second', 'Two')]:
            cells = call_tool('inspect_drawio', dict(source=source, page=page, ids=['n-module-g-1']))['cells']
            self.assertEqual(cells[0]['label'], value)

    def test_unbound_legacy_curve_inference_is_optional(self):
        src = self.files['pptx']
        with ZipFile(src) as deck:
            parts = {k: deck.read(k) for k in deck.namelist()}
        slide = ET.fromstring(parts['ppt/slides/slide1.xml'])
        for props in slide.findall('.//{*}spPr'):
            extensions = props.find('{*}extLst')
            if extensions is not None:
                props.remove(extensions)
        parts['ppt/slides/slide1.xml'] = ET.tostring(slide)
        with ZipFile(src, 'w') as deck:
            for k, data in parts.items():
                deck.writestr(k, data)
        args = dict(source=src, output=str(self.root/'legacy.pptx'), changes=[dict(id='3', x=92)])
        self.assertEqual(len(call_tool('edit_pptx', args)['adjusted_connectors']), 1)
        self.assertEqual(len(call_tool('edit_pptx', dict(args, infer_routes=True))['adjusted_connectors']), 3)


if __name__ == '__main__':
    unittest.main()
