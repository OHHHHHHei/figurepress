from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'plugin' / 'figurepress'))
from pptx_edit import edit_pptx, inspect_pptx
from pptx_export import pptx_bytes
from scene import normalize
from server import call_tool


class SlideEditTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.source = Path(tmp.name) / 'source.pptx'
        self.output = Path(tmp.name) / 'edited.pptx'
        self.source.write_bytes(pptx_bytes(normalize({
            'width': 560, 'height': 240, 'items': [
                {'kind': 'pipeline', 'id': 'p', 'nodes': ['Encoder', 'Output'], 'x': 20, 'y': 30},
                {'kind': 'ellipse', 'id': 'b', 'x': 400, 'y': 20, 'w': 60, 'h': 60},
            ]
        })))

    def test_mcp_edit_runs_line_and_move_node(self):
        args = dict(source=str(self.source), output=str(self.output))
        runs = [dict(text='P', italic=True), dict(text='A&B', script='sub', italic=False)]
        result = call_tool('edit_pptx', dict(**args, changes=[
            {'id': '2', 'x': 40, 'runs': runs, 'style': {'fontFamily': 'Times New Roman', 'fontSize': 20}},
            {'id': '4', 'style': {'stroke': '#777777', 'dashed': True}}]))
        self.assertEqual(result['adjusted_connectors'], ['4'])
        a, edge = call_tool('inspect_pptx', dict(source=str(self.output), ids=['2', '4']))['shapes']
        self.assertEqual(a['runs'], runs)
        self.assertEqual(a['style']['fontFamily'], 'Times New Roman')
        self.assertEqual(a['style']['fontSize'], 20)
        self.assertEqual(edge['style']['stroke'], '#777777')
        self.assertTrue(edge['style']['dashed'] and edge['style']['arrow'])
        self.assertEqual((edge['source'], edge['target']), ('2', '3'))
        self.assertEqual((edge['geometry']['x'], edge['geometry']['w']), (160, 12))
        self.assertEqual(inspect_pptx(self.source)['shapes'][0]['label'], 'Encoder')

    def test_reconnect_and_in_place_edit(self):
        edit_pptx(self.source, self.source, [{'id': '4', 'source': '5'}, {'id': '5', 'x': 420, 'label': 'A\nB'}])
        edge, node = inspect_pptx(self.source, ids=['4', '5'])['shapes']
        self.assertEqual((edge['source'], edge['sourceSite']), ('5', 2))
        self.assertTrue(edge['geometry']['flipH'])
        self.assertEqual(edge['geometry']['x'] + edge['geometry']['w'], 420)
        self.assertEqual(node['label'], 'A\nB')
        edit_pptx(self.source, self.source, [{'id': '4', 'source': None}])
        self.assertNotIn('source', inspect_pptx(self.source, ids=['4'])['shapes'][0])

    def test_table_and_embedded_chart(self):
        # The v0.1.0 table has no dataset binding. Its labels must stay independent of the chart.
        sample = ROOT / 'tests' / 'fixtures' / 'rainfall-unbound.pptx'
        shapes = {s['name']: s for s in inspect_pptx(sample)['shapes']}
        table = shapes['measurements']['id']
        chart = shapes['weekly-totals']['id']
        edit_pptx(sample, self.output, [
            dict(id=table, cells=[dict(row=2, column=1, label='New', style={'fill': '#ABCDEF'})]),
            dict(id=chart, x=501)])
        cells, frame = inspect_pptx(self.output, ids=[table, chart])['shapes']
        self.assertEqual(cells['rows'][1], ['New', '6.2'])
        self.assertEqual(frame['geometry']['x'], 501)
        with ZipFile(sample) as old, ZipFile(self.output) as new:
            self.assertEqual(new.namelist(), old.namelist())
            for name in old.namelist():
                if name != 'ppt/slides/slide1.xml':
                    self.assertEqual(new.read(name), old.read(name))

    def test_reordered_slides_and_group(self):
        with ZipFile(self.source) as deck:
            parts = {k: deck.read(k) for k in deck.namelist()}
        parts['ppt/presentation.xml'] = parts['ppt/presentation.xml'].replace(
            b'<p:sldIdLst>', b'<p:sldIdLst><p:sldId id="257" r:id="second"/>')
        parts['ppt/_rels/presentation.xml.rels'] = parts['ppt/_rels/presentation.xml.rels'].replace(
            b'</Relationships>', b'<Relationship Id="second" Type="r/slide" Target="/ppt/slides/extra.xml"/></Relationships>')
        group = (b'<p:grpSp><p:nvGrpSpPr><p:cNvPr id="9" name="Block"/></p:nvGrpSpPr><p:grpSpPr/>')
        slide = parts['ppt/slides/slide1.xml']
        parts['ppt/slides/extra.xml'] = slide.replace(b'<p:sp>', group+b'<p:sp>', 1).replace(
            b'</p:spTree>', b'</p:grpSp></p:spTree>').replace(b'Encoder', b'First')
        with ZipFile(self.source, 'w') as deck:
            for name, data in parts.items():
                deck.writestr(name, data)
        edit_pptx(self.source, self.output, [{'id': '2', 'label': 'Second'}], slide=2)
        first = inspect_pptx(self.output, ids=['2'])
        self.assertEqual(first['slide_count'], 2)
        self.assertEqual(first['shapes'][0]['parent'], '9')
        self.assertEqual(first['shapes'][0]['label'], 'First')
        self.assertEqual(inspect_pptx(self.output, slide=2)['shapes'][0]['label'], 'Second')
        result = edit_pptx(self.output, self.output, [
            {'id': '2', 'label': 'One'}, {'slide': 2, 'id': '2', 'label': 'Two'}])
        self.assertEqual([r['slide'] for r in result['slides']], [1, 2])
        self.assertEqual([inspect_pptx(self.output, n, ['2'])['shapes'][0]['label'] for n in (1, 2)], ['One', 'Two'])
        with self.assertRaises(ValueError):
            edit_pptx(self.output, self.output, [{'id': '2', 'label': 'Rejected'}, {'slide': 3, 'id': '2', 'x': 4}])
        self.assertEqual(inspect_pptx(self.output, ids=['2'])['shapes'][0]['label'], 'One')

    def test_failed_batch_leaves_original_unchanged(self):
        for invalid in [{'id': '2', 'w': -1}, {'id': 'missing', 'label': 'A'}, {'id': '4', 'source': 'bad'},
                        {'id': '3', 'style': {'rgb': 'blue'}}, {'id': '2', 'runs': [], 'label': 'B'}]:
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                edit_pptx(self.source, self.source, [{'id': '2', 'x': 95}, invalid])
        self.assertEqual(inspect_pptx(self.source)['shapes'][0]['geometry']['x'], 20)
        with self.assertRaises(ValueError):
            inspect_pptx(self.source, slide=0)


if __name__ == '__main__':
    unittest.main()
