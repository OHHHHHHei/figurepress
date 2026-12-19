"""Small in-memory and temporary-file regressions, no desktop apps."""

from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'plugin' / 'figurepress'))
from render import render_figure
from scene import normalize
from server import call_tool
from svg_import import scene_from_svg


def scene(*items, **options):
    return {'width': 520, 'height': 300, 'items': list(items), **options}


class WorkflowTest(unittest.TestCase):
    def test_image_cannot_be_overwritten_even_in_batch(self):
        with TemporaryDirectory() as folder:
            stem = Path(folder) / 'input'
            original = stem.with_suffix('.png')
            original.write_bytes(b'\x89PNG\r\n\x1a\n')
            image = dict(kind='image', id='photo', x=0, y=0, w=20, h=20, src='input.png')
            with self.assertRaisesRegex(ValueError, 'source image'):
                render_figure(scene(image), stem, ['drawio', 'png'], folder)
            self.assertFalse(stem.with_suffix('.drawio').exists())
            self.assertEqual(original.read_bytes(), b'\x89PNG\r\n\x1a\n')

    def test_compact_layout_and_snap(self):
        matrix = dict(kind='matrix', id='m', columns=2, rows=2, fills=['#FFFFFF', '#AAAAAA'])
        bars = dict(kind='distribution', id='d', x=60, w=60, h=20, values=[1, 0, 2])
        flow = dict(kind='pipeline', id='f', x=10, y=80, gap=20, nodes=['A', {'text': 'B', 'h': 20}])
        edge = dict(kind='line', id='e', x1=270.4, y1=100, x2=500, y2=100)
        items = {i['id']: i for i in normalize(scene(matrix, bars, flow, edge, snap=1))['items']}
        self.assertEqual(items['m-2-2']['fill'], '#AAAAAA')
        self.assertEqual(items['d-bar-1']['h'], 10)
        self.assertNotIn('d-bar-2', items)
        self.assertEqual((items['f-2']['x'], items['f-2']['y']), (150, 90))
        self.assertEqual((items['f-edge-1']['fromSide'], items['f-edge-1']['toSide']), ('right', 'left'))
        self.assertEqual((items['e']['from'], items['e']['x1']), ('f-2', 270))
        self.assertNotIn('from', normalize(scene(flow, edge))['items'][-1])

    def test_repeated_graph_preserves_local_edges(self):
        graph = dict(kind='graph', id='g', direction='vertical', nodes=['A', 'B'],
                     edges=[dict(control=[100, 60], **{'from': 1, 'to': 2})])
        group = dict(kind='group', id='block', x=10, items=[graph])
        items = normalize(scene(dict(kind='repeat', id='r', count=2, dx=150, items=[group])))['items']
        self.assertEqual((items[-1]['to'], items[-1]['control']), ('r-2-block-g-2', [260, 60]))
        self.assertEqual((items[-2]['x'], items[-2]['y']), (160, 72))

    def test_svg_and_native_edits(self):
        runs = [{'text': 'P', 'italic': True}, {'text': 'base', 'script': 'sub', 'italic': False}]
        a = dict(kind='ellipse', id='a', x=0, y=0, w=80, h=60, runs=runs)
        b = dict(kind='text', id='b', x=170, y=10, w=80, h=40, text='Input', italic=True)
        curve = dict(kind='line', id='c', to='b', x1=80, y1=30, control=[130, 100], dashed=True)
        bend = dict(kind='line', id='d', x1=0, y1=80, x2=80, y2=60, via=[[80, 80]])
        raw = scene(a, b, curve, bend, background='#FAFAFA')
        with TemporaryDirectory() as tmp:
            files = render_figure(raw, Path(tmp)/'doc', ['drawio', 'svg'])['files']
            imported = normalize(scene_from_svg(files['svg']))
            expected = normalize(raw)
            self.assertEqual(imported['background'], expected['background'])
            self.assertEqual(len(imported['items']), len(expected['items']))
            for item, original in zip(imported['items'], expected['items']):
                for key in ('x', 'y', 'w', 'h', 'x1', 'x2', 'y1', 'y2'):
                    if key in original:
                        self.assertAlmostEqual(item.pop(key), original.pop(key))
                self.assertEqual(item, original)
            path = files['drawio']

            def read(*ids):
                return call_tool('inspect_drawio', {'source': path, 'ids': list(ids)})['cells']

            def edit(*changes):
                call_tool('edit_drawio', {'source': path, 'output': path, 'changes': list(changes)})

            self.assertEqual(read('n-c')[0]['geometry']['control'], [130, 100])
            runs[1]['text'] = 'new & <x>'
            edit(dict(id='n-a', runs=runs), dict(id='n-c', source='n-a', targetPoint=[200, 30], via=[[110, 30]]))
            label, route = read('n-a', 'n-c')
            self.assertEqual(label['runs'], runs)
            self.assertEqual(route['source'], 'n-a')
            self.assertNotIn('target', route)
            self.assertNotIn('sourcePoint', route['geometry'])
            self.assertEqual(route['geometry']['targetPoint'], [200, 30])
            self.assertEqual(route['geometry']['via'], [[110, 30]])
            edit(dict(id='n-c', sourcePoint=[25, 50], control=[20, 30]))
            self.assertEqual(read('n-c')[0]['geometry']['control'], [20, 30])
            edit(dict(id='n-c', via=[]))
            self.assertNotIn('control', read('n-c')[0]['geometry'])
