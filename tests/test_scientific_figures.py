"""Check geometry, data edits and recoverability in the actual native files."""

import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'plugin' / 'figurepress'))

from drawio_edit import edit_diagram
from drawio_read import inspect_diagram
from native_scene import read_native
from pptx_edit import edit_pptx
from pptx_read import inspect_pptx
from quality import validate_figure
from render import render_figure
from scene import normalize
from scene_edit import edit_scene
from scene_sync import inspect_changes, sync_scene, write_imported_scene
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

    def test_beam_passes_through_coating_but_still_hits_a_label_in_the_group(self):
        scene = json.loads((ROOT / 'examples/interferometer.json').read_text())
        files = self.round_trip(scene)
        for fmt in ('pptx', 'drawio'):
            self.assertEqual(validate_figure(source=files[fmt], checks=['edge_crossing'])['issues'], [])
        splitter = next(obj for obj in scene['items'] if obj['id'] == 'split')
        splitter['items'].append(dict(kind='text', id='note', x=1, y=16, w=18, h=16, text='X'))
        files = render_figure(scene, self.root / 'obstacle', ['drawio', 'pptx'])['files']
        for source in files.values():
            issue, = validate_figure(source=source, checks=['edge_crossing'])['issues']
            if source.endswith('.drawio'):
                self.assertEqual(issue['ids'], ['n-input', 'n-split-note'])

    def test_drawio_interval_is_shared_by_traces_but_not_external_edges(self):
        scene = json.loads((ROOT / 'examples/moving-average.json').read_text())
        scene['items'].append(dict(kind='line', id='outside', x1=590, y1=20, x2=590, y2=333))
        source = render_figure(scene, self.root / 'chart', ['drawio'])['files']['drawio']
        issues = validate_figure(source=source, checks=['edge_crossing'])['issues']
        self.assertEqual([i['ids'] for i in issues if 'n-plot-band-2' in i['ids']],
                         [['n-outside', 'n-plot-band-2']])

    def test_repeated_plots_bind_traces_to_their_own_intervals(self):
        scene = json.loads((ROOT / 'examples/moving-average.json').read_text())
        plot = next(item for item in scene['items'] if item['id'] == 'plot')
        scene.update(height=780, items=[dict(kind='repeat', id='g', count=2, dy=400, items=[plot])])
        self.assertEqual(objects(scene)['g-2-plot-series-1']['bus'], 'g-2-plot')
        path = render_figure(scene, self.root / 'plots', ['drawio'])['files']['drawio']
        self.assertEqual(validate_figure(source=path, checks=['edge_crossing'])['issues'], [])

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

    def test_native_corner_limits_and_partial_path_import(self):
        scene = dict(width=360, height=200, items=[
            dict(kind='roundRect', id='pill', x=15, y=15, w=120, h=84.7, radius=84.7/2),
            dict(kind='path', id='p', d='M150 15 C160 25 200 60 250 70Z', fill='#123456')])
        files = self.round_trip(scene)
        malformed = self.root / 'external.pptx'
        with ZipFile(files['pptx']) as old, ZipFile(malformed, 'w') as new:
            for entry in old.namelist():
                data = old.read(entry)
                if entry == 'ppt/slides/slide1.xml':
                    data = data.replace(b'val 50000', b'val 60000').replace(b'<a:close></a:close>', b'')
                new.writestr(entry, data)
        diagram = Path(files['drawio'])
        diagram.write_text(diagram.read_text().replace('arcSize=84.7', 'arcSize=120')
                           .replace('shape=stencil(', 'flipH=1;shape=stencil('))
        for source in (malformed, diagram):
            raw, issues = read_native(source, partial=True)
            self.assertEqual(len(issues), 1)
            pill, = normalize(raw)['items']
            self.assertEqual(pill['radius'], pill['h']/2)

    def test_contrast_inside_filled_contours_and_wrapped_cjk(self):
        for shape in [dict(kind='path', d='M20 20 L250 20 Q280 90 250 150 L20 150Z'),
                      dict(kind='polyline', closed=True, points=[[20, 20], [250, 20], [250, 150], [20, 150]])]:
            label = dict(id='phrase', kind='text', text='多头自注意力机制用于建模长程依赖', wrap=True,
                         x=42, y=35, w=100, h=100, textColor='#FFFFFF')
            scene = dict(items=[dict(shape, id='dark', fill='#102030'), label])
            args = dict(scene=scene, checks=['low_contrast'], required_text=['自注意力机制'])
            self.assertEqual(validate_figure(**args)['issues'], [])
            label['textColor'] = '#000000'
            self.assertEqual(validate_figure(**args)['counts'], {'low_contrast': 1})

    def test_relative_path_edit_moves_endpoints_and_handles(self):
        self.source.write_text(json.dumps(dict(items=[dict(kind='path', id='contour', d='M0 0 Q5 0 10 10')])))
        result = edit_scene(self.source, self.root / 'edited', [dict(id='contour', dx=7, dy=9)], ['svg'])
        item, = json.loads(Path(result['files']['json']).read_text())['items']
        self.assertEqual(item['d'], 'M 7 9 Q 12 9 17 19')

    def test_concave_gap_uses_the_page_color_in_all_formats(self):
        scene = dict(width=250, height=220, items=[
            dict(kind='path', id='L', d='M10 10 L55 10 L55 140 L225 140 L225 190 L10 190 Z', fill='#102030'),
            dict(kind='text', id='gap', x=75, y=28, w=122, h=50, text='Gap', textColor='#FFFFFF')])
        for source in self.round_trip(scene).values():
            report = validate_figure(source=source, checks=['low_contrast'])
            self.assertEqual(report['counts'], {'low_contrast': 1})
            self.assertEqual(report['issues'][0]['background'], '#FFFFFF')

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
        for invalid in [dict(id='p-y-3', text='10 mV'), dict(id='p-x-axis', y1=100)]:
            with self.assertRaisesRegex(ValueError, 'ticks'):
                edit_scene(self.source, self.root / 'bad', [invalid])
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

    def test_native_plot_translation_and_linked_data_edits(self):
        plot = dict(id='plot', kind='linePlot', x=24, y=18, series=[dict(name='A', dataset='score')])
        outer = dict(id='group', kind='group', native=True, items=[plot])
        for group in (plot, outer):
            scene = dict(width=680, height=410, datasets={'score': dict(labels=['A','B','C'], values=[2,4,6])},
                         items=[group, dict(id='copy', kind='text', x=20, y=320, w=60, h=30, dataset='score', index=2),
                                dict(id='word', kind='text', x=120, y=320, w=90, h=30, text='helo')])
            files = self.round_trip(scene)
            for fmt, edit in [('pptx', edit_pptx), ('drawio', edit_diagram)]:
                path, dest = files[fmt], self.root / ('edited.'+fmt)
                if fmt == 'pptx':
                    shapes = {o['name']: o for o in inspect_pptx(path)['shapes']}
                else:
                    shapes = {o.get('scene_id'): o for o in inspect_diagram(path)['cells']}
                report = validate_figure(source=path, checks=['dataset_mismatch'])
                self.assertEqual(report['data_status'], 'unverifiable')
                with self.assertRaisesRegex(ValueError, 'edit_scene'):
                    edit(path, dest, [dict(id=shapes['copy']['id'], label='9')])
                moved = shapes[group['id']]
                edit(path, dest, [dict(id=moved['id'], x=moved['geometry']['x']+30),
                                  dict(id=shapes['word']['id'], label='hello')])
                revision = sync_scene(self.source, dest, self.root / 'new', ['svg'])
                self.assertEqual(revision['issues'], [])
                self.assertEqual(len(revision['changes']), 2)
                self.assertFalse(inspect_changes(revision['files']['json'], dest)['changes'])

    def test_reimport_cannot_decouple_a_table_from_its_static_trace(self):
        scene = dict(width=540, height=500, datasets={'obs': dict(labels=['A', 'B', 'C'], values=[2, 4, 6])},
                     items=[dict(kind='linePlot', id='plot', series=[dict(name='Test', dataset='obs')]),
                            dict(kind='table', id='table', x=12, y=310, w=280, h=160, dataset='obs')])
        for fmt, path in render_figure(scene, self.root / 'original', ['pptx', 'drawio'])['files'].items():
            result = write_imported_scene(path, self.root / 'flat', [fmt])
            source = result['files']['json']
            for args in (dict(scene_path=source), dict(source=result['files'][fmt])):
                report = validate_figure(**args, checks=['dataset_mismatch'])
                self.assertEqual(report['data_status'], 'unverifiable')
            for target in (dict(id='table'), dict(dataset='obs')):
                change = dict(target, data=[dict(index=2, value=9)])
                with self.assertRaisesRegex(ValueError, 'edit_scene'):
                    edit_scene(source, self.root / 'bad', [change], ['svg'])
            self.assertFalse((self.root / 'bad.json').exists())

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
