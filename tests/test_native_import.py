"""Native page selection, conversion fidelity and partial imports."""

import json
from math import hypot
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'plugin' / 'figurepress'))
from native_scene import read_native
from render import render_figure
from scene import normalize
from scene_sync import inspect_changes, merge_scene
from server import call_tool


class NativeImportTest(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def test_published_examples_match_json(self):
        source = ROOT / 'examples' / 'rainfall.json'
        for suffix in ('.pptx', '.drawio'):
            with self.subTest(suffix=suffix):
                report = inspect_changes(source, source.with_suffix(suffix))
                self.assertEqual(report['changes'], [])
                self.assertEqual(report['issues'], [])

    def test_drawio_ports_containers_and_labels_survive_conversion(self):
        source = ROOT / 'tests' / 'fixtures' / 'drawio-containers.drawio'
        result = call_tool('import_figure', dict(source=str(source), output=str(self.root / 'converted'),
                                                 formats=['drawio', 'pptx']))
        self.assertEqual(result['issues'], [])
        files = result['files']
        scene = json.loads(Path(files['json']).read_text(encoding='utf-8'))
        items = {item['id']: item for item in normalize(scene)['items']}

        self.assertEqual((items['x']['kind'], items['y']['kind']), ('ellipse', 'ellipse'))
        feedback = items['feedback']
        self.assertEqual((feedback['from'], feedback['to']), ('y', 'x'))
        self.assertTrue(feedback['arrow'])
        self.assertEqual(feedback['control'], [164, 228])
        # Project the port (0.23, 0.91) from the circle centre onto its rim.
        self.assertAlmostEqual(feedback['x1'], 244 - 36 * .27 / hypot(.27, .41))
        self.assertEqual((items['filter']['kind'], items['filter']['closed']), ('polyline', True))
        branch = items['branch']
        self.assertEqual((branch['from'], branch['to']), ('summary-frame', 'mix-frame'))
        self.assertTrue(branch['dashed'])
        self.assertEqual(items['into-box']['toOffset'], 0.25)
        self.assertEqual((items['mix-label']['text'], items['mix-label']['x']), ('Signal', 547))
        self.assertEqual(items['summary-value']['runs'], [
            dict(text='p', italic=True), dict(text='out', italic=False, script='sub')])
        for fmt in ('drawio', 'pptx'):
            with self.subTest(fmt=fmt):
                report = inspect_changes(files['json'], files[fmt])
                self.assertEqual(report['changes'], [])
                self.assertEqual(report['issues'], [])

    def test_pptx_preserves_zero_stroke_width(self):
        bar = dict(id='bar', kind='rect', x=10, y=10, w=100, h=20, stroke='none', strokeWidth=0)
        scene = dict(width=200, height=100, items=[bar])
        files = render_figure(scene, self.root / 'bar', ['pptx'])['files']
        imported, issues = read_native(files['pptx'])
        self.assertEqual(issues, [])
        self.assertEqual(imported['items'][0]['strokeWidth'], 0)

    def test_drawio_child_name_does_not_shadow_page_cell(self):
        source = self.root / 'ids.drawio'
        source.write_text('''<mxGraphModel><root>
          <mxCell id="x" parent="g" vertex="1" style="rhombus;"><mxGeometry width="50" height="50"/></mxCell>
          <mxCell id="g" vertex="1" style="group;"><mxGeometry width="50" height="50"/></mxCell>
          <mxCell id="g-x" vertex="1"><mxGeometry x="130" width="50" height="50"/></mxCell>
          <mxCell id="link" source="x" target="g-x" edge="1"><mxGeometry relative="1"/></mxCell>
        </root></mxGraphModel>''')
        scene, issues = read_native(source)
        self.assertEqual(issues, [])
        items = {i['id']: i for i in normalize(scene)['items']}
        link = items['link']
        self.assertEqual(link['to'], 'g-x')
        self.assertEqual(items[link['from']]['kind'], 'diamond')
        self.assertEqual(items[link['to']]['kind'], 'rect')

    def test_drawio_unsupported_shape_and_pixel_offset_are_reported(self):
        source = self.root / 'partial.drawio'
        source.write_text('''<mxGraphModel><root>
          <mxCell id="tri" vertex="1" style="triangle;"><mxGeometry width="50" height="50"/></mxCell>
          <mxCell id="box" vertex="1"><mxGeometry width="50" height="50"/></mxCell>
          <mxCell id="link" source="box" target="box" edge="1" style="entryX=1;entryY=0.5;entryDy=7;">
            <mxGeometry relative="1"/>
          </mxCell>
        </root></mxGraphModel>''')
        scene, issues = read_native(source, partial=True)
        self.assertCountEqual([issue['id'] for issue in issues], ['tri', 'link'])
        self.assertEqual([item['id'] for item in scene['items']], ['box'])

    def test_failed_import_does_not_replace_json(self):
        small = dict(width=80, height=80, items=[dict(id='a', kind='rect', x=10, y=10, w=40, h=40)])
        source = render_figure(small, self.root / 'small', ['drawio'])['files']['drawio']
        target = self.root / 'previous.json'
        target.write_text('previous revision')
        with self.assertRaisesRegex(ValueError, 'PPTX slide'):
            call_tool('import_figure', dict(source=source, output=str(target), formats=['pptx']))
        self.assertEqual(target.read_text(), 'previous revision')
        self.assertFalse(target.with_suffix('.pptx').exists())

    def test_import_all_drawio_pages(self):
        source = str(self.root / 'pages.drawio')
        document = ET.parse(ROOT / 'examples' / 'rainfall.drawio')
        clone = ET.fromstring(ET.tostring(document.getroot()[0]))
        clone.set('name', 'Second')
        document.getroot().append(clone)
        document.write(source, encoding='utf-8')
        result = call_tool('import_figure', {'source': source, 'output': str(self.root / 'page'),
                                             'formats': ['drawio'], 'all_pages': True})
        self.assertEqual(len(result['pages']), 2)
        self.assertTrue((self.root / 'page-1.json').is_file())
        self.assertTrue((self.root / 'page-2.json').is_file())

    def test_partial_import_keeps_supported_objects_and_reports_issue(self):
        scene = {'width': 100, 'height': 80, 'items': [
            {'id': 'good', 'kind': 'rect', 'x': 1, 'y': 1, 'w': 20, 'h': 20, 'text': 'A'},
            {'id': 'edge', 'kind': 'line', 'from': 'bad', 'to': 'good', 'arrow': True},
            {'id': 'bad', 'kind': 'rect', 'x': 30, 'y': 1, 'w': 20, 'h': 20, 'text': 'B'},
            {'id': 'last', 'kind': 'rect', 'x': 60, 'y': 1, 'w': 20, 'h': 20, 'text': 'C'}]}
        source = render_figure(scene, self.root / 'partial-source', ['drawio'])['files']['drawio']
        document = ET.parse(source)
        cell = next(node for node in document.iter() if node.get('id') == 'n-bad')
        cell.set('style', cell.get('style', '').replace('shape=rectangle', 'shape=hexagon'))
        document.write(source, encoding='utf-8')
        result = call_tool('import_figure', {'source': source, 'output': str(self.root / 'partial'),
                                             'formats': ['drawio']})
        self.assertTrue(result['files']['json'])
        self.assertCountEqual(result['skipped_objects'], ['n-bad', 'n-edge'])
        imported = json.loads(Path(result['files']['json']).read_text())
        self.assertEqual([item['id'] for item in imported['items']], ['good', 'last'])
        base = self.root / 'base.json'
        base.write_text(json.dumps(scene))
        merged = merge_scene(base, base, source, self.root / 'incomplete', ['svg'])
        self.assertFalse(merged['merged'])
        self.assertFalse((self.root / 'incomplete.json').exists())

    def test_drawio_start_arrow_is_imported_as_reversed_editable_edge(self):
        scene = {'width': 200, 'height': 100, 'items': [
            {'id': 'a', 'kind': 'rect', 'x': 10, 'y': 20, 'w': 40, 'h': 30},
            {'id': 'b', 'kind': 'rect', 'x': 140, 'y': 20, 'w': 40, 'h': 30},
            {'id': 'edge', 'kind': 'line', 'from': 'a', 'to': 'b', 'arrow': True,
             'fromSide': 'right', 'toSide': 'left', 'fromOffset': 0.25, 'toOffset': 0.75,
             'via': [[70, 28], [130, 42]]}]}
        source = render_figure(scene, self.root / 'start-arrow', ['drawio'])['files']['drawio']
        document = ET.parse(source)
        cell = next(node for node in document.iter() if node.get('id') == 'n-edge')
        cell.set('style', cell.get('style').replace('startArrow=none;endArrow=block',
                                                    'startArrow=classic;endArrow=none'))
        document.write(source, encoding='utf-8')
        result = call_tool('import_figure', {'source': source, 'output': str(self.root / 'start-arrow-import'),
                                             'formats': ['drawio']})
        edge = next(item for item in json.loads(Path(result['files']['json']).read_text())['items']
                    if item['id'] == 'edge')
        self.assertEqual((edge['from'], edge['to']), ('b', 'a'))
        self.assertEqual((edge['fromSide'], edge['toSide']), ('left', 'right'))
        self.assertEqual((edge['fromOffset'], edge['toOffset']), (0.75, 0.25))
        self.assertEqual(edge['via'], [[130, 42], [70, 28]])
        self.assertTrue(edge['arrow'])

    def test_rotated_shape_round_trips_through_native_formats(self):
        scene = {'width': 200, 'height': 120, 'items': [
            {'id': 'rotated', 'kind': 'roundRect', 'x': 40, 'y': 30,
             'w': 80, 'h': 30, 'text': 'rotated', 'rotation': 25}]}
        files = render_figure(scene, self.root / 'rotated', ['drawio', 'pptx'])['files']
        for native in files.values():
            imported, issues = read_native(native)
            self.assertFalse(issues)
            self.assertEqual(imported['items'][0]['rotation'], 25)
