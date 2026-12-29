"""Native page selection, conversion fidelity and partial imports."""

import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'plugin' / 'figurepress'))
from native_scene import read_native
from render import render_figure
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
