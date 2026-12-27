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
from scene_sync import inspect_changes


def indexed(view):
    return {item['id']: item for item in view['items']}


class CompositionTests(unittest.TestCase):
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
