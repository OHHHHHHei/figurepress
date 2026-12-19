"""Portable scene, routing and diagnostic tests. No native renderers required."""

import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'plugin' / 'figurepress'))
from quality import validate_figure
from routing import crosses
from scene import line_points, normalize
from server import call_tool


def scene(*items):
    return dict(width=800, height=500, items=list(items))


def box(name, x, y, **kwargs):
    return dict(id=name, kind='rect', x=x, y=y, w=50, h=30, **kwargs)


class LayoutTests(unittest.TestCase):
    def test_ranks_branches_and_joins_in_both_directions(self):
        for direction, axis in [('horizontal', 'x'), ('vertical', 'y')]:
            raw = scene(dict(kind='graph', id='flow', layout='layered', direction=direction,
                             nodes=['A', 'B', 'C', 'D'], edges=[[1, 3], [3, 4], [1, 2], [2, 4]]))
            items = normalize(raw)['items']
            a, b, c, d = items[:4]
            self.assertLess(a[axis], b[axis])
            self.assertEqual(b[axis], c[axis])
            self.assertGreater(d[axis], c[axis])
            for line in items[4:]:
                path = line_points(line)
                self.assertTrue(all(x == u or y == v for (x, y), (u, v) in zip(path, path[1:])))
            self.assertEqual(validate_figure(scene=raw, checks=['edge_crossing'])['issues'], [])

    def test_cycle_rejected_only_for_layered_layout(self):
        graph = dict(kind='graph', id='g', nodes=['A', 'B'], edges=[[1, 2], [2, 1]])
        self.assertEqual(len(normalize(scene(graph))['items']), 4)
        with self.assertRaisesRegex(ValueError, 'acyclic'):
            normalize(scene(dict(graph, layout='layered')))

    def test_route_detours_around_obstacle_and_manual_path_wins(self):
        line = {'kind': 'line', 'id': 'edge', 'from': 'a', 'to': 'b', 'route': 'orthogonal'}
        raw = scene(box('a', 10, 80), box('b', 320, 80), box('wall', 160, 80), line)
        edge = normalize(raw)['items'][-1]
        self.assertTrue(edge['via'])
        points = line_points(edge)
        self.assertFalse(any(crosses(a, b, (160, 80, 210, 110)) for a, b in zip(points, points[1:])))
        line.pop('route')
        self.assertEqual(validate_figure(scene=raw)['counts']['edge_crossing'], 1)
        line['control'] = [200, 0]
        self.assertEqual(normalize(raw)['items'][-1]['control'], [200, 0])

    def test_reusable_components(self):
        data = json.loads((ROOT / 'examples' / 'components.json').read_text(encoding='utf-8'))
        items = normalize(data)['items']
        self.assertEqual(sum(i['kind'] == 'ellipse' for i in items), 9)
        self.assertEqual(sum(i['kind'] == 'line' and i['id'].startswith('dense-') for i in items), 20)
        self.assertEqual(sum(i.get('stack') == 'stack-planes' for i in items), 4)
        self.assertTrue(any(i.get('to') == 'attention-attn-output' for i in items))
        self.assertEqual(validate_figure(scene=data, checks=['edge_crossing', 'outside_canvas'])['issues'], [])

    @patch('quality._fonts', return_value={'arial': None})
    def test_diagnostics_and_result_limit(self, fonts):
        raw = scene(box('a', -2, 10, text='This is far too long', fontFamily='Unavailable'),
                    box('b', 22, 10), box('c', 110, 13))
        out = call_tool('validate_figure', {'scene': raw, 'limit': 2})
        self.assertTrue(out['truncated'])
        self.assertEqual(len(out['issues']), 2)
        self.assertTrue({'overlap', 'text_overflow', 'outside_canvas', 'missing_font'} <= out['counts'].keys())
        row = scene(box('a', 10, 10), box('b', 100, 14), box('c', 250, 10))
        self.assertEqual(validate_figure(scene=row)['counts'], {'misalignment': 1, 'uneven_spacing': 1})
        self.assertEqual(validate_figure(scene=row, checks=['overlap'])['issues'], [])


if __name__ == '__main__':
    unittest.main()
