"""Focused tests for fit:true label-adaptive sizing in pipeline and graph layouts."""

import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'plugin' / 'figurepress'))
from quality import validate_figure
from scene import normalize
from scene_edit import edit_scene


def _by_id(scene):
    return {item['id']: item for item in normalize(scene)['items']}


class FitLayoutTests(unittest.TestCase):
    def test_pipeline_fit_expands_english_cjk_multiline_and_runs_without_overflow(self):
        raw = {
            'theme': 'paper',
            'width': 1200,
            'height': 300,
            'defaults': {'fontFamily': 'Arial', 'fontSize': 18},
            'items': [{
                'kind': 'pipeline',
                'id': 'p',
                'x': 20,
                'y': 40,
                'gap': 30,
                'fit': True,
                'nodes': [
                    'Input',
                    'Multi-Scale Cross-Attention Encoder',
                    '多尺度特征融合模块',
                    '局部意图\n非对称门控\n稀疏筛选',
                    {'runs': [
                        {'text': 'L', 'italic': True},
                        {'text': 'rec', 'script': 'sub'},
                        {'text': ' + λL', 'italic': True},
                        {'text': '0,long', 'script': 'sub'},
                    ], 'fontSize': 22},
                ],
            }],
        }
        items = _by_id(raw)
        # Short label keeps default minimum 120x40; long/multiline/runs expand without shrinking fontSize.
        self.assertEqual((items['p-1']['w'], items['p-1']['h']), (120, 40))
        self.assertGreater(items['p-2']['w'], 220)
        self.assertGreater(items['p-3']['w'], 160)
        self.assertGreater(items['p-4']['h'], 65)
        self.assertEqual(items['p-5']['fontSize'], 22)
        self.assertGreater(items['p-5']['w'], 120)
        self.assertGreater(items['p-5']['h'], 40)
        # Spacing and edge attachment respect the fitted widths.
        for i in range(1, 5):
            left, right = items[f'p-{i}'], items[f'p-{i+1}']
            self.assertAlmostEqual(right['x'] - (left['x'] + left['w']), 30, places=3)
        report = validate_figure(scene=raw, checks=['text_overflow', 'overlap', 'edge_crossing', 'detached_endpoint'])
        self.assertEqual(report['issues'], [])

    def test_layered_graph_fit_handles_shapes_explicit_minimums_and_routing(self):
        raw = {
            'theme': 'paper',
            'width': 960,
            'height': 420,
            'defaults': {'fontFamily': 'Arial', 'fontSize': 16},
            'items': [{
                'kind': 'graph',
                'id': 'g',
                'layout': 'layered',
                'x': 30,
                'y': 30,
                'gap': 40,
                'siblingGap': 28,
                'fit': True,
                'nodes': [
                    {'id': 'src', 'text': 'A'},
                    {'id': 'top', 'kind': 'rect', 'text': 'Local Intent\nExtraction', 'w': 200, 'h': 64},
                    {'id': 'bot', 'kind': 'diamond', 'text': 'T > 2?'},
                    {'id': 'out', 'kind': 'roundRect', 'text': 'Length-Adaptive Mixture'},
                ],
                'edges': [[1, 2], [1, 3], [2, 4], [3, 4]],
            }],
        }
        items = _by_id(raw)
        # Single-letter ellipse stays at 40x40 minimum; explicit w/h acts as minimum floor.
        self.assertEqual((items['src']['w'], items['src']['h']), (40, 40))
        self.assertGreaterEqual(items['top']['w'], 200)
        self.assertGreaterEqual(items['top']['h'], 64)
        self.assertGreater(items['bot']['w'], 90)
        self.assertGreater(items['bot']['h'], 40)
        self.assertGreater(items['out']['w'], 160)
        # Rank spacing respects the widest node in rank 1.
        rank1_right = max(items['top']['x'] + items['top']['w'], items['bot']['x'] + items['bot']['w'])
        self.assertAlmostEqual(items['out']['x'] - rank1_right, 40, places=3)
        report = validate_figure(scene=raw, checks=['text_overflow', 'overlap', 'edge_crossing', 'detached_endpoint'])
        self.assertEqual(report['issues'], [])

    def test_defaults_and_node_font_size_affect_fit_including_inside_group(self):
        base = {
            'width': 800,
            'height': 260,
            'defaults': {'fontSize': 14},
            'items': [{
                'kind': 'group',
                'id': 'grp',
                'x': 20,
                'y': 20,
                'items': [{
                    'kind': 'pipeline',
                    'id': 'p',
                    'x': 0,
                    'y': 0,
                    'w': 60,
                    'h': 30,
                    'fit': True,
                    'nodes': ['Feature Alignment', {'text': 'Big Node', 'fontSize': 28, 'bold': True}],
                }],
            }],
        }
        small = _by_id(base)
        bigger = json.loads(json.dumps(base))
        bigger['defaults']['fontSize'] = 24
        large = _by_id(bigger)
        self.assertGreater(large['grp-p-1']['w'], small['grp-p-1']['w'])
        self.assertGreater(large['grp-p-1']['h'], small['grp-p-1']['h'])
        # Node-level fontSize overrides defaults in both scenes.
        self.assertEqual(small['grp-p-2']['w'], large['grp-p-2']['w'])
        self.assertEqual(small['grp-p-2']['fontSize'], 28)

    def test_omitting_fit_preserves_legacy_dimensions_and_validates_boolean(self):
        raw = {
            'width': 600,
            'height': 200,
            'items': [{
                'kind': 'pipeline',
                'id': 'p',
                'x': 20,
                'y': 20,
                'nodes': ['Very Long Legacy Label That Must Stay Fixed Width'],
            }],
        }
        legacy = _by_id(raw)
        self.assertEqual((legacy['p-1']['w'], legacy['p-1']['h']), (120, 40))

        bad = json.loads(json.dumps(raw))
        bad['items'][0]['fit'] = 'yes'
        with self.assertRaisesRegex(ValueError, 'fit must be true or false'):
            normalize(bad)

    def test_edit_scene_keeps_relative_offset_consistent_with_fitted_defaults(self):
        raw = {
            'width': 900,
            'height': 240,
            'defaults': {'fontSize': 22},
            'items': [{
                'kind': 'pipeline',
                'id': 'p',
                'x': 20,
                'y': 30,
                'gap': 24,
                'fit': True,
                'nodes': ['编码器特征对齐模块', 'Decoder'],
            }],
        }
        before = _by_id(raw)['p-2']['x']
        with TemporaryDirectory() as tmp:
            src = Path(tmp) / 'scene.json'
            src.write_text(json.dumps(raw, ensure_ascii=False), encoding='utf-8')
            out = edit_scene(src, Path(tmp) / 'revised', [{'id': 'p-2', 'dx': 15}], formats=['svg'])
            revised = json.loads(Path(out['files']['json']).read_text(encoding='utf-8'))
            self.assertEqual(revised['overrides']['p-2']['dx'], 15)
            after = _by_id(revised)['p-2']['x']
            self.assertAlmostEqual(after - before, 15, places=3)


if __name__ == '__main__':
    unittest.main()
