"""Stable IDs, native imports and controlled writeback."""

import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'plugin' / 'figurepress'))
from render import render_figure
from scene_sync import inspect_changes, merge_scene, sync_scene
from server import call_tool


class SceneSyncTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.source = ROOT / 'examples' / 'rainfall.json'
        self.files = render_figure(json.loads(self.source.read_text()), self.root / 'base',
                                   ['pptx', 'drawio'])['files']

    def test_import_round_trip_keeps_dataset(self):
        for fmt, native in self.files.items():
            out = call_tool('import_figure', {'source': native, 'output': str(self.root / ('import-' + fmt)),
                                             'formats': ['svg']})
            scene = json.loads(Path(out['files']['json']).read_text())
            self.assertEqual(scene['datasets']['weekly']['values'], [6.2, 9.1, 4.8])
            self.assertEqual(len(scene['items']), 12)

    def test_native_edits_are_reported_and_synced(self):
        native = Path(self.files['pptx'])
        edited = self.root / 'edited.pptx'
        call_tool('edit_pptx', {'source': str(native), 'output': str(edited), 'changes': [
            {'id': '4', 'label': '手动调整', 'x': 66},
            {'id': '12', 'cells': [{'row': 2, 'column': 2, 'label': '6.205'}]}]})
        report = inspect_changes(self.source, edited)
        self.assertEqual(report['changes'], [
            {'id': 'measurements', 'data': [{'index': 1, 'value': 6.205}]},
            {'id': 'station', 'text': '手动调整', 'x': 66}])
        result = sync_scene(self.source, edited, self.root / 'synced', ['drawio'])
        saved = json.loads(Path(result['files']['json']).read_text())
        self.assertEqual(saved['items'][2]['text'], '手动调整')
        self.assertEqual(saved['items'][2]['x'], 66)
        self.assertEqual(saved['datasets']['weekly']['values'][0], 6.205)

    def test_move_resize_and_unchanged_revision(self):
        geometry = dict(x=66, y=154, w=245, h=55)
        for fmt, ident in [('pptx', '4'), ('drawio', 'n-station')]:
            with self.subTest(format=fmt):
                edited = self.root / ('moved.' + fmt)
                call_tool('edit_' + fmt, dict(source=self.files[fmt], output=str(edited),
                                              changes=[dict(id=ident, **geometry)]))
                result = sync_scene(self.source, edited, self.root / 'rev', [fmt])
                self.assertEqual(result['changes'], [dict(id='station', **geometry)])
                same = sync_scene(result['files']['json'], edited, self.root / 'copy', ['svg'])
                self.assertEqual(same['updated'], [])
                self.assertTrue(Path(same['files']['svg']).is_file())
                merged = merge_scene(self.source, result['files']['json'], edited, self.root / 'merged', ['svg'])
                self.assertTrue(merged['merged'])
                self.assertEqual(merged['updated'], [])

    def test_data_merge_preserves_style_and_detects_small_cell_conflict(self):
        scene = json.loads(self.source.read_text())
        table = next(item for item in scene['items'] if item['id'] == 'measurements')
        table['fill'] = '#CCDDEE'
        scene['datasets']['weekly']['labels'][0] = 'Station A'
        current = self.root / 'current.json'
        current.write_text(json.dumps(scene))
        edited = self.root / 'data.pptx'
        call_tool('edit_pptx', dict(source=self.files['pptx'], output=str(edited), changes=[
            {'id': '12', 'cells': [{'row': 2, 'column': 2, 'label': '6.205'}]}]))
        result = merge_scene(self.source, current, edited, self.root / 'combined', ['drawio'])
        saved = json.loads(Path(result['files']['json']).read_text())
        self.assertEqual(saved['items'][10]['fill'], '#CCDDEE')
        self.assertEqual(saved['datasets']['weekly']['labels'][0], 'Station A')
        self.assertEqual(saved['datasets']['weekly']['values'][0], 6.205)
        scene['datasets']['weekly']['values'][0] = 6.204
        current.write_text(json.dumps(scene))
        result = merge_scene(self.source, current, edited, self.root / 'conflict', ['svg'])
        self.assertEqual(result['conflicts'], [dict(id='measurements', field='data[1].value',
                                                   base=6.2, current=6.204, native=6.205)])
        self.assertFalse(result['merged'])
        self.assertFalse((self.root / 'conflict.json').exists())


