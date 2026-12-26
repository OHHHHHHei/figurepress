"""Small regression checks for FigurePress 0.9 scene workflows."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'plugin' / 'figurepress'))
from bootstrap import bootstrap
from api import normalize_formats
from render import render_figure
from scene_schema import CURRENT_SCHEMA_VERSION, migrate_scene
from scene_sync import merge_scene
from server import call_tool, handle
from visual_diff import visual_diff


class V09WorkflowTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.raw = json.loads((ROOT / 'examples' / 'rainfall.json').read_text())

    def test_schema_migration_is_explicit(self):
        migrated = migrate_scene(dict(self.raw))
        self.assertEqual(migrated['schemaVersion'], CURRENT_SCHEMA_VERSION)
        with self.assertRaises(ValueError):
            migrate_scene({'schemaVersion': CURRENT_SCHEMA_VERSION + 1, 'items': []})

    def test_three_way_merge_keeps_nonconflicting_edits(self):
        base = self.root / 'base.json'
        base.write_text(json.dumps(self.raw, ensure_ascii=False))
        native_file = render_figure(self.raw, self.root / 'native', ['pptx'])['files']['pptx']
        edited_native = self.root / 'edited.pptx'
        call_tool('edit_pptx', {'source': native_file, 'output': str(edited_native),
                                'changes': [{'id': '4', 'label': 'Native'}]})
        current = json.loads(json.dumps(self.raw))
        current['items'][0]['text'] = 'Current'
        current_file = self.root / 'current.json'
        current_file.write_text(json.dumps(current, ensure_ascii=False))
        result = merge_scene(base, current_file, edited_native, self.root / 'merged', ['drawio'])
        self.assertTrue(result['merged'])
        saved = json.loads((self.root / 'merged.json').read_text())
        self.assertEqual(saved['items'][0]['text'], 'Current')
        self.assertEqual(saved['items'][2]['text'], 'Native')

    def test_three_way_merge_reports_conflict_without_output(self):
        base = self.root / 'base.json'
        base.write_text(json.dumps(self.raw, ensure_ascii=False))
        native_file = render_figure(self.raw, self.root / 'native', ['pptx'])['files']['pptx']
        edited_native = self.root / 'edited.pptx'
        call_tool('edit_pptx', {'source': native_file, 'output': str(edited_native),
                                'changes': [{'id': '4', 'label': 'Native'}]})
        current = json.loads(json.dumps(self.raw))
        current['items'][2]['text'] = 'Current'
        current_file = self.root / 'current.json'
        current_file.write_text(json.dumps(current, ensure_ascii=False))
        result = merge_scene(base, current_file, edited_native, self.root / 'conflict', ['drawio'])
        self.assertFalse(result['merged'])
        self.assertEqual(result['conflicts'][0]['field'], 'text')
        self.assertEqual(result['conflicts'][0]['base'], '记录逐日雨量')
        self.assertFalse((self.root / 'conflict.json').exists())

    def test_three_way_merge_reports_dataset_base_value(self):
        base = self.root / 'base.json'
        base.write_text(json.dumps(self.raw, ensure_ascii=False))
        native_file = render_figure(self.raw, self.root / 'native', ['pptx'])['files']['pptx']
        edited_native = self.root / 'edited.pptx'
        call_tool('edit_pptx', {'source': native_file, 'output': str(edited_native),
                                'changes': [{'id': '12', 'cells': [{'row': 2, 'column': 2, 'label': '8.8'}]}]})
        current = json.loads(json.dumps(self.raw))
        current['datasets']['weekly']['values'][0] = 7.7
        current_file = self.root / 'current.json'
        current_file.write_text(json.dumps(current, ensure_ascii=False))
        result = merge_scene(base, current_file, edited_native, self.root / 'data-conflict', ['drawio'])
        self.assertFalse(result['merged'])
        conflict = next(item for item in result['conflicts'] if item['field'] == 'data[1].value')
        self.assertEqual((conflict['base'], conflict['current'], conflict['native']), (6.2, 7.7, 8.8))

    def test_import_all_drawio_pages(self):
        source = render_figure(self.raw, self.root / 'source', ['drawio'])['files']['drawio']
        document = ET.parse(source)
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
        from native_scene import read_native
        scene = {'width': 200, 'height': 120, 'items': [
            {'id': 'rotated', 'kind': 'roundRect', 'x': 40, 'y': 30,
             'w': 80, 'h': 30, 'text': 'rotated', 'rotation': 25}]}
        files = render_figure(scene, self.root / 'rotated', ['drawio', 'pptx'])['files']
        for native in files.values():
            imported, issues = read_native(native)
            self.assertFalse(issues)
            self.assertEqual(imported['items'][0]['rotation'], 25)

    def test_mcp_boundary_rejects_missing_and_unknown_arguments(self):
        missing = handle({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call',
                          'params': {'name': 'import_figure', 'arguments': {'output': '/tmp/out'}}})
        self.assertTrue(missing['result']['isError'])
        unknown = handle({'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call',
                          'params': {'name': 'figurepress_bootstrap', 'arguments': {'extra': True}}})
        self.assertTrue(unknown['result']['isError'])
        self.assertEqual(normalize_formats(['drawio', 'drawio', 'pptx']), ['drawio', 'pptx'])
        with self.assertRaises(ValueError):
            normalize_formats(['unknown'])

    def test_bootstrap_without_install_is_diagnostic_only(self):
        result = bootstrap(False)
        self.assertIn('python', result)
        self.assertIn('capabilities', result)
        self.assertFalse(result['installed'])

    @unittest.skipUnless(__import__('importlib').util.find_spec('resvg') is not None,
                         'optional resvg renderer')
    def test_visual_diff_writes_before_after_preview(self):
        before = self.root / 'before.json'
        after = self.root / 'after.json'
        scene = {'width': 100, 'height': 80,
                 'items': [{'id': 'box', 'kind': 'rect', 'x': 1, 'y': 1,
                            'w': 20, 'h': 20, 'text': 'A'}]}
        before.write_text(json.dumps(scene))
        scene['items'][0]['x'] = 10
        after.write_text(json.dumps(scene))
        result = visual_diff(before, after, self.root / 'diff.png', width=320)
        self.assertTrue(Path(result['comparison']).is_file())
        self.assertEqual(result['before']['width'], 320)


if __name__ == '__main__':
    unittest.main()
