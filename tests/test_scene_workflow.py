"""Small regressions for incremental editing, fast previews and live diagnostics."""

from importlib.util import find_spec
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'plugin/figurepress'))
from cli import _run as run_cli
from scene import normalize
from scene_schema import CURRENT_SCHEMA_VERSION, migrate_scene
from server import call_tool, RUNNING_VERSION
from visual_diff import visual_diff


class SceneWorkflowTest(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.scene = self.root/'input.json'
        self.scene.write_text(json.dumps(dict(width=480, height=210, items=[
            dict(id='r', kind='rect', x=240, y=130, w=80, h=40, fill='#FF0000'),
            dict(id='flow', kind='pipeline', nodes=['A', 'B'])])), encoding='utf-8')

    def edit(self, *changes):
        return call_tool('edit_scene', dict(source=str(self.scene), output=str(self.root/'revision'),
                                           changes=list(changes), formats=['pptx', 'drawio', 'svg']))

    def test_schema_migration_is_explicit(self):
        scene = json.loads(self.scene.read_text())
        migrated = migrate_scene(scene)
        self.assertEqual(migrated['schemaVersion'], CURRENT_SCHEMA_VERSION)
        self.assertNotIn('schemaVersion', scene)
        scene['schemaVersion'] = CURRENT_SCHEMA_VERSION + 1
        for check in (migrate_scene, normalize):
            with self.assertRaisesRegex(ValueError, 'newer than supported'):
                check(scene)

    def test_cli_edit_and_inspect(self):
        changes = self.root / 'changes.json'
        changes.write_text(json.dumps([dict(id='flow-1', text='Reader')]))
        result = run_cli(['edit-scene', str(self.scene), '--changes', str(changes),
                          '--output', str(self.root / 'revision'), '--formats', 'pptx', 'pptx'])
        self.assertEqual(set(result['files']), {'json', 'pptx'})
        slide = run_cli(['inspect-pptx', result['files']['pptx'], '--slide', '1', '--query', 'Reader'])
        self.assertEqual([shape['label'] for shape in slide['shapes']], ['Reader'])

    def test_patch_source_and_expanded_node(self):
        result = self.edit(dict(id='r', dx=12), dict(id='flow-1', text='Encoder'))
        files = result['files']
        self.assertEqual(set(files), {'json', 'pptx', 'svg', 'drawio'})
        scene = json.loads(Path(files['json']).read_text())
        self.assertEqual(scene['items'][0]['x'], 252)
        self.assertEqual(scene['items'][1]['kind'], 'pipeline')
        self.assertEqual(normalize(scene)['items'][1]['text'], 'Encoder')
        for fmt, key in [('pptx', 'shapes'), ('drawio', 'cells')]:
            obj, = call_tool('inspect_'+fmt, dict(source=files[fmt], query='Encoder'))[key]
            self.assertEqual(obj['label'], 'Encoder')
        with self.assertRaises(ValueError):
            self.edit(dict(id='missing', text='unknown'))
        self.assertEqual(json.loads(Path(files['json']).read_text()), scene)

    def test_adjusted_child_follows_nested_layout_in_either_order(self):
        flow = dict(kind='pipeline', id='p', nodes=['A', 'B'])
        copies = dict(kind='repeat', id='copies', count=2, dx=300, items=[flow], native=True)
        group = dict(kind='group', id='encoder', x=100, native=True, items=[copies])
        self.scene.write_text(json.dumps(dict(width=900, height=200, items=[group])))
        move = dict(id='encoder', dx=100)
        child = dict(id='encoder-copies-1-p-1', dx=20)
        for changes in ([move, child], [child, move], [child]):
            path = Path(self.edit(*changes)['files']['json'])
            if len(changes) == 1:
                call_tool('edit_scene', dict(source=str(path), changes=[move], output=str(path)))
            a, b, edge, other = normalize(json.loads(path.read_text()))['items'][:4]
            self.assertEqual((a['x'], b['x'], edge['x1'], other['x']), (220, 352, 340, 500))

    def test_patch_dataset(self):
        self.scene = ROOT/'examples/rainfall.json'
        files = self.edit(dict(id='measurements', data=[dict(index=1, value=8.8)]))['files']
        scene = json.loads(Path(files['json']).read_text(encoding='utf-8'))
        self.assertEqual(scene['datasets']['weekly']['values'][0], 8.8)
        for fmt in ('pptx', 'drawio'):
            result = call_tool('validate_figure', dict(source=files[fmt], checks=['dataset_mismatch']))
            self.assertEqual(result['data_status'], 'consistent')

    @unittest.skipUnless(find_spec('resvg') and find_spec('PIL'), 'optional PNG renderer')
    def test_fast_crop_renders_correct_region(self):
        from PIL import Image
        files = self.edit(dict(id='r', dx=10))['files']
        for fmt in ('json', 'svg'):
            args = dict(source=files[fmt], output=str(self.root/'detail.png'), mode='fast',
                        ids=['r'], padding=0, width=960)
            result = call_tool('render_preview', args)
            self.assertEqual(result['mode'], 'fast')
            with Image.open(result['output']) as image:
                self.assertEqual(image.size, (160, 80))
                self.assertEqual(image.getpixel((80, 40))[:3], (255, 0, 0))

    @unittest.skipUnless(find_spec('resvg') and find_spec('PIL'), 'optional PNG renderer')
    def test_visual_diff_writes_before_after_preview(self):
        after = self.edit(dict(id='r', x=250))['files']['json']
        result = visual_diff(self.scene, after, self.root / 'diff.png', width=320)
        self.assertTrue(Path(result['comparison']).is_file())
        self.assertEqual(result['before']['width'], 320)

    def test_bootstrap_without_install_is_diagnostic_only(self):
        result = call_tool('figurepress_bootstrap', {})
        self.assertIn('python', result)
        self.assertIn('capabilities', result)
        self.assertFalse(result['installed'])

    def test_live_session_reports_version_and_tool_drift(self):
        status = call_tool('figurepress_status', dict(client_tools=['render_figure'], expected_version='old'))
        self.assertEqual(status['runtime_version'], RUNNING_VERSION)
        self.assertIn('edit_scene', status['tools'])
        self.assertEqual(len(status['differences']), 2)
        self.assertIn('fast_preview', status['capabilities'])
