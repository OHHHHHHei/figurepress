"""Check geometry, data edits and recoverability in the actual native files."""

import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'plugin' / 'figurepress'))

from quality import validate_figure
from render import render_figure
from scene import normalize
from scene_edit import edit_scene
from scene_sync import inspect_changes
from svg_import import scene_from_svg
from vector_path import commands


def objects(scene):
    return {item['id']: item for item in normalize(scene)['items']}


class ScientificFigures(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.source = self.root / 'scene.json'

    def round_trip(self, scene):
        self.source.write_text(json.dumps(scene))
        files = render_figure(scene, self.root / 'figure')['files']
        for fmt in ('drawio', 'pptx'):
            result = inspect_changes(self.source, files[fmt])
            self.assertEqual(result['issues'], [], fmt)
            self.assertEqual(result['changes'], [], fmt)
        return files

    def test_custom_curve_and_radius_are_native(self):
        curve = 'M5 10 C25 -30 80 60 120 20 Q70 120 5 60 L5 10 Z'
        scene = dict(width=300, height=180, items=[
            dict(kind='group', id='g', native=True, x=24, y=23, items=[
                dict(kind='path', id='shape', d=curve, fill='#ABCDEF'),
                dict(kind='roundRect', id='box', radius=8, x=145, y=15, w=100, h=90),
                dict(kind='path', id='line', d='M0 115 L100 115')])])
        files = self.round_trip(scene)
        self.assertEqual(validate_figure(scene=scene, checks=['outside_canvas'])['issues'], [])
        with ZipFile(files['pptx']) as package:
            xml = package.read('ppt/slides/slide1.xml')
            self.assertIn(b'a:cubicBezTo', xml)
            self.assertIn(b'a:quadBezTo', xml)
            self.assertNotIn(b'p:pic', xml)
        recovered = objects(scene_from_svg(files['svg']))
        self.assertEqual(recovered['g-box']['radius'], 8)
        self.assertEqual(recovered['g-shape']['d'], objects(scene)['g-shape']['d'])

    def test_import_rotates_control_points_too(self):
        path = self.root / 'shape.svg'
        path.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="140" height="120">'
                        '<path id="p" transform="rotate(90 50 50)" d="M10 20 C20 40 60 60 80 80Z"/></svg>')
        ops = commands(objects(scene_from_svg(path))['p']['d'])
        self.assertEqual(ops[1], ('C', ((60, 20), (40, 60), (20, 80))))

    def test_rejects_ambiguous_or_incomplete_paths(self):
        for d in ('M0 0 H10 Z', 'M0 1 C3 4Z', 'M0 0 L4 5 M3 3 L4 4Z', 'M0 0 Q 2 1 4 3'):
            with self.subTest(d=d), self.assertRaises(ValueError):
                normalize(dict(items=[dict(kind='path', id='p', d=d, fill='#FF0000')]))
        with self.assertRaisesRegex(ValueError, 'radius'):
            normalize(dict(items=[dict(kind='roundRect', id='n', radius=20, x=0, y=0, w=30, h=60)]))

    def test_wrapped_labels_follow_the_routed_geometry(self):
        scene = dict(width=560, height=300, items=[
            dict(kind='pipeline', id='p', x=12, y=14, w=135, h=32, wrap=True,
                 nodes=['Input', 'One deliberately long label', 'Output']),
            dict(kind='line', id='q', x1=60, y1=210, x2=460, y2=210, control=[260, 110],
                 label='Gradient', labelOffset=[0, -18]),
            dict(kind='line', id='r', x1=40, y1=250, via=[[120, 250]], x2=360, y2=250,
                 label='Update', labelPosition=0.25)])
        self.round_trip(scene)
        shapes = objects(scene)
        self.assertIn('\n', shapes['p-2']['text'])
        self.assertGreater(shapes['p-2']['h'], 32)
        label = shapes['q-label']
        self.assertEqual(label['y'] + label['h']/2, 142)
        self.assertEqual(shapes['r-label']['x'] + shapes['r-label']['w']/2, 120)
        result = edit_scene(self.source, self.root / 'edit', [dict(id='q', x2=500)], ['svg'])
        revised = objects(json.loads(Path(result['files']['json']).read_text()))['q-label']
        self.assertEqual(revised['x'] - label['x'], 10)

    def test_plot_on_uneven_grid_uses_linked_values_and_intervals(self):
        scene = dict(datasets={'obs': dict(labels=['A', 'B', 'C'], values=[2, 4, 6])}, items=[
            dict(kind='linePlot', id='p', xValues=[1, 2, 5], yDomain=[0, 10], series=[
                dict(name='Observed', dataset='obs', lower=[1, 3, 5], upper=[4, 7, 9]),
                dict(name='Baseline', values=[2, 2, 2], dashed=True)]),
            dict(kind='text', id='copy', x=12, y=340, w=70, h=30, dataset='obs', index=2)])
        self.round_trip(scene)
        obj = objects(scene)
        x, y = obj['p-series-1']['via'][0]
        axis = obj['p-x-axis']
        self.assertAlmostEqual((x-axis['x1']) / (axis['x2']-axis['x1']), .25)
        self.assertEqual(len(obj['p-band-1']['points']), 6)
        self.assertTrue(obj['p-swatch-2']['dashed'])
        change = dict(dataset='obs', data=[dict(index=2, value=6)])
        recolor = dict(id='p-series-1', stroke='#BB4433')
        result = edit_scene(self.source, self.root / 'edit', [change, recolor], ['svg'])
        revised = objects(json.loads(Path(result['files']['json']).read_text()))
        self.assertEqual(revised['copy']['text'], '6')
        self.assertEqual(revised['p-swatch-1']['stroke'], '#BB4433')
        self.assertLess(revised['p-series-1']['via'][0][1], y)
        with self.assertRaisesRegex(ValueError, 'sample coordinates'):
            edit_scene(self.source, self.root / 'bad', [dict(id='p-series-1', via=[[10, 10]])])
        with self.assertRaisesRegex(ValueError, 'conflicting'):
            edit_scene(self.source, self.root / 'bad', [change, dict(id='copy', data=[dict(index=2, value=4)])])
        with self.assertRaisesRegex(ValueError, 'lower'):
            edit_scene(self.source, self.root / 'bad', [dict(dataset='obs', data=[dict(index=2, value=8)])])

    def test_plot_requires_consistent_observations(self):
        base = dict(name='Sample', values=[-2, 0, 2])
        for patch in (dict(xValues=[2, 2, 3]), dict(yDomain=[0, 1]), dict(series=[base, dict(name='B', values=[1, 2])]),
                      dict(series=[dict(base, lower=[0, 1, 2])])):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                normalize(dict(items=[{'id': 'p', 'kind': 'linePlot', 'series': [base], **patch}]))
        scene = dict(items=[dict(id='legend', kind='legend', entries=[dict(name='Stable', dashed=True)]),
                            dict(id='p', kind='linePlot', y=80, legend=False, series=[dict(name='Stable', values=[0, 0])])])
        self.round_trip(scene)
        self.assertTrue(objects(scene)['legend-swatch-1']['dashed'])

    def test_worked_example_matches_window_calculation(self):
        scene = json.loads((ROOT / 'examples' / 'moving-average.json').read_text())
        signal = [0, 0] + scene['datasets']['signal']['values']
        windows = list(zip(signal, signal[1:], signal[2:]))
        self.assertEqual(scene['datasets']['mean']['values'], [sum(w)/3 for w in windows])
        band = next(item for item in scene['items'] if item['kind'] == 'linePlot')['series'][1]
        self.assertEqual(band['lower'], list(map(min, windows)))
        self.assertEqual(band['upper'], list(map(max, windows)))
        self.assertFalse(validate_figure(scene=scene, checks=['edge_overlap', 'edge_crossing'])['issues'])
        self.round_trip(scene)
