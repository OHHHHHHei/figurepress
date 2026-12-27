"""Arranged modules use their measured extents and keep their editing identities."""

import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'plugin' / 'figurepress'))

from render import render_figure
from scene import normalize
from scene_edit import edit_scene
from scene_sync import inspect_changes, merge_scene, sync_scene
from server import call_tool


def indexed(view):
    return {item['id']: item for item in view['items']}


class CompositionTests(unittest.TestCase):
    def test_absolute_position_uses_new_layout_regardless_of_edit_order(self):
        flow = dict(kind='pipeline', id='p', fit=True, nodes=['A', 'B', 'C'])
        move = dict(id='p-3', x=700)
        label = dict(id='p-1', text='An expanded input label for a longer pipeline')
        with TemporaryDirectory() as folder:
            source = Path(folder) / 'base.json'
            source.write_text(json.dumps(dict(width=1050, height=200, items=[flow])))
            for changes in ([label, move], [move, label], [move, label, dict(id='p-3', dx=12)]):
                result = edit_scene(source, Path(folder) / 'updated', changes, ['svg'])
                items = indexed(normalize(json.loads(Path(result['files']['json']).read_text())))
                self.assertGreater(items['p-1']['w'], 120)
                self.assertEqual(items['p-3']['x'], 712 if len(changes) == 3 else 700)
                self.assertEqual(items['p-edge-2']['x2'], items['p-3']['x'])

    def test_native_writeback_keeps_manual_positions_when_siblings_grow(self):
        flow = dict(kind='pipeline', id='p', fit=True, nodes=['A', 'B', 'C'])
        row = dict(kind='group', id='g', layout='row', y=100, items=[
            dict(kind='rect', id=key, w=80, h=40, text=key) for key in ('a', 'b')])
        scene = dict(width=1050, height=200, items=[flow, row])
        with TemporaryDirectory() as folder:
            source = Path(folder) / 'base.json'
            source.write_text(json.dumps(scene))
            files = render_figure(scene, source.with_suffix(''), ['drawio', 'pptx'])['files']
            for fmt, path in files.items():
                with self.subTest(format=fmt):
                    native = Path(folder) / ('edited.' + fmt)
                    ids = ('n-p-1', 'n-p-3', 'n-g-a', 'n-g-b') if fmt == 'drawio' else ('2', '4', '7', '8')
                    edits = [dict(id=ids[0], label='An expanded input label for a longer pipeline'),
                             dict(id=ids[1], x=700), dict(id=ids[2], w=180), dict(id=ids[3], x=400)]
                    call_tool('edit_' + fmt, dict(source=path, output=str(native), changes=edits))
                    result = sync_scene(source, native, Path(folder) / 'synced', [fmt])
                    self.assertEqual(result['issues'], [])
                    items = indexed(normalize(json.loads(Path(result['files']['json']).read_text())))
                    self.assertGreater(items['p-1']['w'], 120)
                    self.assertEqual(items['g-a']['w'], 180)
                    self.assertEqual((items['p-3']['x'], items['g-b']['x']), (700, 400))

    def test_merge_distinguishes_a_manual_move_from_automatic_reflow(self):
        flow = dict(kind='pipeline', id='p', fit=True, nodes=['A', 'B', 'C'])
        scene = dict(width=1050, height=200, items=[flow])
        with TemporaryDirectory() as folder:
            root = Path(folder)
            base = root / 'base.json'
            base.write_text(json.dumps(scene))
            diagram = render_figure(scene, root / 'base', ['drawio'])['files']['drawio']
            moved = root / 'moved.drawio'
            call_tool('edit_drawio', dict(source=diagram, output=str(moved), changes=[dict(id='n-p-3', x=700)]))
            changes = [dict(id='p-1', text='A label that widens the first node')]
            current = edit_scene(base, root / 'current', changes, ['svg'])['files']['json']
            result = merge_scene(base, current, moved, root / 'merged', ['svg'])
            self.assertTrue(result['merged'])
            merged = indexed(normalize(json.loads(Path(result['output']).read_text())))
            self.assertEqual(merged['p-3']['x'], 700)
            self.assertEqual(merged['p-1']['text'], changes[0]['text'])

            spaced = root / 'spaced.json'
            spaced.write_text(json.dumps(dict(scene, items=[dict(flow, gap=88)])))
            result = merge_scene(base, spaced, moved, root / 'combined', ['svg'])
            self.assertTrue(result['merged'])
            merged = indexed(normalize(json.loads(Path(result['output']).read_text())))
            self.assertEqual(merged['p-2']['x'], merged['p-1']['w'] + 88)
            self.assertEqual(merged['p-3']['x'], 700)

            changes.append(dict(id='p-3', x=600))
            current = edit_scene(base, root / 'current', changes, ['svg'])['files']['json']
            result = merge_scene(base, current, moved, root / 'conflict', ['svg'])
            self.assertFalse(result['merged'])
            self.assertEqual(result['conflicts'][0]['current'], 600)
            self.assertFalse((root / 'conflict.json').exists())

    def test_merge_keeps_local_position_when_native_label_expands(self):
        flow = dict(kind='pipeline', id='p', fit=True, nodes=['A', 'B', 'C'])
        scene = dict(width=1050, height=200, items=[flow])
        with TemporaryDirectory() as folder:
            root = Path(folder)
            base = root / 'base.json'
            base.write_text(json.dumps(scene))
            diagram = render_figure(scene, root / 'base', ['drawio'])['files']['drawio']
            current = edit_scene(base, root / 'current', [dict(id='p-3', x=600)], ['svg'])['files']['json']
            native = root / 'edited.drawio'
            label = 'An expanded input label for a longer pipeline'
            call_tool('edit_drawio', dict(source=diagram, output=str(native), changes=[dict(id='n-p-1', label=label)]))
            result = merge_scene(base, current, native, root / 'merged', ['svg'])
            self.assertTrue(result['merged'])
            merged = indexed(normalize(json.loads(Path(result['output']).read_text())))
            self.assertEqual(merged['p-1']['text'], label)
            self.assertGreater(merged['p-2']['x'], indexed(normalize(scene))['p-2']['x'])
            self.assertEqual(merged['p-3']['x'], 600)

    def test_nested_groups_keep_the_same_grid_and_native_ids(self):
        source = ROOT / 'examples/dilation.json'
        scene = json.loads(source.read_text())
        view = normalize(scene)
        items = indexed(view)
        a = items['scale-rate1-grid-1-7']
        b = items['scale-rate2-grid-1-1']
        self.assertEqual((a['y'], b['x'] - a['x'] - a['w']), (b['y'], 48))
        self.assertEqual(b['groups'], ('scale-rate2',))
        self.assertEqual(view['width'], 702)
        with TemporaryDirectory() as folder:
            files = render_figure(scene, Path(folder) / 'dilation', ['pptx', 'drawio'])['files']
            for path in files.values():
                check = inspect_changes(source, path)
                self.assertEqual((check['issues'], check['changes']), ([], []))

    def test_resize_and_relabel_keep_connectors_and_move_following_blocks(self):
        row = dict(kind='group', id='row', layout='row', gap=19, align='end', items=[
            dict(kind='rect', id='a', text='A'),
            dict(kind='line', id='path', **{'from': 'a', 'to': 'b'}),
            dict(kind='text', id='b', text='B'),
            dict(kind='matrix', id='c', columns=3)])
        base = normalize(dict(items=[row]))
        patches = {'row-a': {'w': 136}, 'row-b': {'text': 'A much longer label'}}
        view = normalize(dict(items=[row], overrides=patches))
        items = indexed(view)
        a, b, c = (items[key] for key in ('row-a', 'row-b', 'row-c-1-1'))
        self.assertEqual(a['y']+a['h'], c['y']+c['h'])
        self.assertEqual(b['x'], a['x']+136+19)
        self.assertEqual(c['x'], b['x']+b['w']+19)
        self.assertEqual(items['row-path']['x2'], b['x'])
        self.assertGreater(view['width'], base['width'])

    def test_layout_follows_linked_text_and_edited_pipeline_labels(self):
        scene = dict(datasets={'d': dict(labels=['Day'], values=[4])}, items=[
            dict(kind='group', id='g', layout='column', align='start', items=[
                dict(id='caption', kind='text', dataset='d', field='label', index=1),
                dict(id='p', kind='pipeline', fit=True, nodes=['A', 'B'])])])
        original = indexed(normalize(scene))
        with TemporaryDirectory() as folder:
            source = Path(folder) / 'input.json'
            source.write_text(json.dumps(scene))
            changes = [dict(id='g-caption', data=[dict(index=1, label='Day of observation')]),
                       dict(id='g-p-1', text='Multi-scale feature alignment')]
            result = edit_scene(source, Path(folder) / 'edited', changes, ['svg'])
            updated = indexed(normalize(json.loads(Path(result['files']['json']).read_text())))
        self.assertGreater(updated['g-caption']['w'], original['g-caption']['w'])
        self.assertGreater(updated['g-p-2']['x'], original['g-p-2']['x'])
        self.assertEqual(updated['g-p-2']['x'], updated['g-p-edge-1']['x2'])

    def test_invalid_arrangement_is_actionable(self):
        row = dict(kind='group', id='g', layout='row', items=[dict(id='a', kind='text', text='A')])
        for key, value in [('layout', 'grid'), ('align', 'top'), ('gap', -1)]:
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, key):
                normalize(dict(items=[dict(row, **{key: value})]))
        with self.assertRaisesRegex(ValueError, 'height'):
            normalize(dict(width=500, items=[row]))
