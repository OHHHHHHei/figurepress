"""Appearance compatibility, semantic guides and native round trips."""

from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'plugin' / 'figurepress'))

from native_scene import read_native
from quality import validate_figure
from render import render_figure
from reroute import changed_paths
from scene import normalize
from svg_import import scene_from_svg


def indexed(raw):
    return {i['id']: i for i in normalize(raw)['items']}


class FigureDesignTests(unittest.TestCase):
    def test_new_theme_leaves_existing_scenes_alone(self):
        group = dict(kind='group', id='g', native=True, items=[
            dict(id='p', kind='pipeline', nodes=['A', {'text': 'B', 'kind': 'roundRect', 'fill': '#CCDDFF'}]),
            dict(id='a', kind='attention', y=70), dict(id='m', kind='matrix', columns=3, y=350)])
        raw = dict(width=900, height=450, items=[group])
        old, new = indexed(raw), indexed(dict(raw, theme='paper'))
        self.assertEqual(old, indexed(dict(raw, theme='classic')))
        for key in ('g-p-1', 'g-a-q'):
            self.assertEqual((old[key]['kind'], new[key]['kind']), ('roundRect', 'rect'))
        self.assertEqual(old['g-a-q']['fill'], '#E4F1F7')
        self.assertEqual(old['g-m-1-1']['fill'], '#D4E3EB')
        self.assertEqual(new['g-a-q']['fill'], '#FFFFFF')
        self.assertEqual((new['g-p-2']['kind'], new['g-p-2']['fill']), ('roundRect', '#CCDDFF'))
        with self.assertRaisesRegex(ValueError, 'theme'):
            normalize(dict(raw, theme='invalid'))

    def test_roles_and_outlines_in_native_files(self):
        shapes = [('rect', 'panel'), ('roundRect', 'panel'), ('ellipse', 'junction'), ('diamond', 'accent')]
        items = [dict(id=k, kind=k, x=i*100, y=20, w=82, h=42, dashed=True, role=r, fill='#F0F0F0')
                 for i, (k, r) in enumerate(shapes)]
        items += [dict(kind='text', id='memo', x=110, y=90, w=80, h=24, text='Note', role='annotation'),
                  dict(kind='line', id='line', x1=10, y1=130, x2=375, y2=130, role='accent')]
        scene = dict(width=420, height=160, items=items)

        def roles(raw):
            return {key: (v['kind'], v.get('role'), v.get('dashed')) for key, v in indexed(raw).items()}

        with TemporaryDirectory() as folder:
            files = render_figure(scene, Path(folder)/'panel', ['pptx', 'drawio', 'svg'])['files']
            for fmt, path in files.items():
                with self.subTest(format=fmt):
                    if fmt == 'svg':
                        restored = scene_from_svg(path)
                    else:
                        restored, issues = read_native(path)
                        self.assertFalse(issues)
                    self.assertEqual(roles(restored), roles(scene))
                    check = validate_figure(source=path, checks=['heavy_panel'], target_width_mm=85)
                    hierarchy = check['paper']['hierarchy']
                    self.assertEqual(hierarchy['accent_count'], 2)
                    self.assertEqual(hierarchy['tinted_panel_coverage'], .1025)

    def test_guides_do_not_hide_real_obstacles(self):
        frame = dict(id='f', kind='rect', x=90, y=55, w=60, h=50, role='panel')
        point = dict(id='p', kind='ellipse', x=236, y=76, w=8, h=8, role='junction')
        line = dict(kind='line', id='flow', x1=20, y1=80, x2=360, y2=80)
        scene = dict(width=400, height=150, items=[frame, point, line])
        self.assertEqual(validate_figure(scene=scene, checks=['edge_crossing'])['issues'], [])
        line['route'] = 'orthogonal'
        self.assertFalse(indexed(scene)['flow'].get('via'))
        del frame['role']
        self.assertTrue(indexed(scene)['flow']['via'])
        del line['route']
        self.assertEqual(validate_figure(scene=scene, checks=['edge_crossing'])['issues'][0]['ids'], ['flow', 'f'])
        frame['role'] = 'unknown'
        with self.assertRaisesRegex(ValueError, 'role'):
            normalize(scene)

    def test_native_groups_separate_alignment_checks(self):
        def row(name, x):
            return dict(kind='group', id=name, x=x, native=True, items=[dict(kind='matrix', id='m', columns=3)])

        scene = dict(width=360, height=100, items=[row('a', 10), row('b', 155)])
        self.assertFalse(validate_figure(scene=scene, checks=['uneven_spacing'])['issues'])
        scene['overrides'] = {'a-m-1-3': {'dx': 9}}
        issue, = validate_figure(scene=scene, checks=['uneven_spacing'])['issues']
        self.assertTrue(all(key.startswith('a-') for key in issue['ids']))

    def test_label_only_edit_keeps_routes(self):
        node = dict(kind='rect', id='x', x=10, y=10, w=40, h=40, text='Old')
        line = {'kind': 'line', 'id': 'e', 'route': 'orthogonal', 'from': 'x',
                'x1': 50, 'y1': 30, 'x2': 210, 'y2': 30, 'via': [[80, 30], [80, 65], [160, 65], [160, 30]]}
        view = dict(width=250, height=120, items=[node, line])
        self.assertEqual(list(changed_paths(view, dict(view, items=[dict(node, text='New'), line]))), [])
