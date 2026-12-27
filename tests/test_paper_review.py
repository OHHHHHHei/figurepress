"""Paper checks use the final width, not the preview resolution."""

import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'plugin' / 'figurepress'))

from paper_review import PAPER_CHECKS
from quality import validate_figure
from render import render_figure
from server import call_tool


def review(*items, **options):
    # At 127 mm, the page is 360 pt wide and a scene unit is half a point.
    scene = dict(width=720, height=240, items=list(items))
    return validate_figure(scene=scene, checks=list(PAPER_CHECKS), target_width_mm=127, **options)


class PaperReviewTests(unittest.TestCase):
    def test_opt_in_and_argument_validation(self):
        scene = dict(width=100, height=50, items=[dict(id='x', kind='text', text='x', x=0, y=0, w=20, h=20)])
        self.assertNotIn('paper', validate_figure(scene=scene, checks=['overlap']))
        for width in (0, -12, '85', True, float('inf')):
            with self.assertRaisesRegex(ValueError, 'target_width_mm'):
                validate_figure(scene=scene, checks=['small_text'], target_width_mm=width)
        with self.assertRaisesRegex(ValueError, 'target_width_mm'):
            validate_figure(scene=scene, checks=['small_script'])

    def test_formula_and_width(self):
        item = dict(id='formula', kind='text', x=5, y=5, w=90, h=30, fontSize=12,
                    runs=[{'text': 's'}, {'text': 'i', 'script': 'sub'}])
        result = review(item)
        self.assertEqual(result['counts'], {'small_script': 1})
        self.assertEqual(result['paper']['text']['min_pt'], 6)
        self.assertEqual(result['paper']['script']['min_pt'], 4.32)
        self.assertEqual(result['issues'][0]['suggested_font_px'], 13)
        self.assertEqual(result['paper']['hierarchy']['status'], 'unmarked')

    def test_many_labels_do_not_hide_hierarchy(self):
        panel = dict(kind='rect', role='panel', w=400, h=240, fill='#F5F8FE', y=0)
        labels = [dict(id=str(i), kind='text', text='a', fontSize=9, x=i*12, y=90, w=12, h=14)
                  for i in range(40)]
        result = review(dict(panel, id='a', x=-40), dict(panel, id='b', x=32), *labels, limit=2)
        self.assertEqual(result['paper']['hierarchy']['tinted_panel_coverage'], .6)
        self.assertEqual(result['counts'], {'heavy_panel': 1, 'small_text': 1})
        self.assertEqual(result['issues'][1]['affected'], 40)
        self.assertLessEqual(len(result['issues'][1]['ids']), 5)
        self.assertFalse(result['truncated'])

    def test_only_marked_accents_count(self):
        line = dict(kind='line', role='accent', x1=1, x2=62)
        result = review(dict(kind='matrix', id='m', rows=3, columns=3, fill='#FF0000'),
                        dict(kind='rect', id='p', x=0, y=0, w=720, h=240, role='panel', fill='none'),
                        *(dict(line, id=str(i), y1=i*10, y2=i*10) for i in range(5)))
        self.assertEqual(result['counts'], {'excess_accent': 1})
        self.assertEqual(result['paper']['hierarchy']['accent_count'], 5)

    def test_table_and_fitted_chart_labels(self):
        table = dict(id='t', kind='table', x=10, y=10, w=150, h=70, rows=[['a', 'b'], ['c', 'd']], fontSize=9)
        chart = dict(id='c', kind='chart', x=200, y=10, w=240, h=48, labels=['a'], values=[2], fontSize=20)
        result = review(table, chart)
        self.assertEqual(result['issues'][0]['ids'], ['t', 'c'])
        self.assertEqual(result['paper']['text']['checked'], 2)

    def test_native_edge_label_and_missing_size(self):
        scene = dict(width=720, height=240, items=[dict(kind='line', id='link', x1=10, y1=50, x2=500, y2=50)])
        with TemporaryDirectory() as folder:
            path = render_figure(scene, Path(folder)/'link', ['drawio'])['files']['drawio']
            xml = ET.parse(path)
            edge = xml.find('.//mxCell[@edge="1"]')
            edge.set('value', 'tiny')
            for size in ('5', None):
                edge.set('style', 'fontSize=5;' if size else 'endArrow=none;')
                xml.write(path)
                report = call_tool('validate_figure', dict(source=path, target_width_mm=127))
                if size:
                    self.assertEqual(report['counts'], {'small_text': 1})
                    self.assertEqual(report['paper']['text']['min_pt'], 2.5)
                else:
                    self.assertEqual(report['paper']['unmeasured']['count'], 1)

    def test_small_width_is_advisory(self):
        args = dict(scene_path=str(ROOT/'examples'/'edge-filter.json'), checks=['small_text'])
        small = call_tool('validate_figure', dict(args, target_width_mm=85))
        wide = call_tool('validate_figure', dict(args, target_width_mm=128))
        self.assertTrue(small['issues'][0]['advisory'])
        self.assertEqual(wide['issues'], [])
        json.dumps(small, allow_nan=False)
