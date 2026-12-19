"""Stable IDs, native imports and controlled writeback."""

import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'plugin' / 'figurepress'))
from render import render_figure
from scene_sync import inspect_changes, sync_scene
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
            {'id': '12', 'cells': [{'row': 2, 'column': 2, 'label': '8.8'}]}]})
        report = inspect_changes(self.source, edited)
        self.assertEqual(report['changes'], [
            {'id': 'measurements', 'data': [{'index': 1, 'value': 8.8}]},
            {'id': 'station', 'text': '手动调整'}])
        result = sync_scene(self.source, edited, self.root / 'synced', ['drawio'])
        saved = json.loads(Path(result['files']['json']).read_text())
        self.assertEqual(saved['items'][2]['text'], '手动调整')
        self.assertEqual(saved['datasets']['weekly']['values'][0], 8.8)


