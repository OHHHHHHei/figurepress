"""Design-guidance examples, palette resolution and offline metadata search."""

from io import BytesIO
import json
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / 'plugin' / 'figurepress'
sys.path.insert(0, str(PLUGIN))

import reference_search
from render import render_figure
from scene import normalize
from scene_sync import inspect_changes
from server import call_tool


class PaletteTests(unittest.TestCase):
    def test_gallery_pages_rank_figures_and_distinguish_pairs_from_sets(self):
        for kind in ('pair', 'set'):
            rows = []
            for offset in range(0, 100, 10):
                page = call_tool('list_palettes', dict(kind=kind, offset=offset, limit=10))
                self.assertEqual(page['matched'], 100)
                rows.extend(page['results'])
            self.assertEqual(len({row['id'] for row in rows}), 100)
            counts = [row['count'] for row in rows]
            self.assertEqual(counts, sorted(counts, reverse=True))
            if kind == 'set':
                self.assertTrue(all(row['exclusive'] == row['count'] for row in rows))
            else:
                self.assertGreater(rows[0]['count'], rows[0]['exclusive'])

    def test_three_color_set_resolves_in_chart_order(self):
        result = call_tool('list_palettes', dict(kind='set', color_count=3, limit=1))
        entry, = result['results']
        scene = dict(width=220, height=130, theme='paper', palette=entry['id'],
                     items=[dict(kind='matrix', id='m', columns=3, fills=['$a', '$b', '$c'])])
        self.assertEqual([item['fill'] for item in normalize(scene)['items']], entry['colors'])
        with self.assertRaisesRegex(ValueError, 'set'):
            call_tool('list_palettes', dict(kind='pair', color_count=3))

    def test_example_switches_without_replacing_literals_or_roles(self):
        scene = json.loads((ROOT / 'examples/edge-filter.json').read_text(encoding='utf-8'))
        focus = normalize(scene)
        mono = normalize(dict(scene, palette='mono'))
        for view, color in [(focus, '#A0472E'), (mono, '#171717')]:
            items = {obj['id']: obj for obj in view['items']}
            self.assertEqual(items['before-a-to-i']['stroke'], color)
            self.assertEqual(items['before-a-weight']['textColor'], color)
            self.assertEqual(items['before-a-to-i']['role'], 'accent')
            self.assertEqual(items['before-i']['fill'], '#E8EEF0')

    def test_palette_reaches_expanded_cells_and_overrides(self):
        raw = dict(width=220, height=130, palette='sequential', defaults={'stroke': '$5'},
                   items=[dict(kind='matrix', id='m', columns=3, fills=['$1', '$2', '$3'])],
                   overrides={'m-1-3': {'fill': '$4'}})
        items = normalize(raw)['items']
        self.assertEqual([obj['fill'] for obj in items], ['#EDF4F8', '#BEDAE8', '#4082AA'])
        self.assertEqual(items[0]['stroke'], '#144C72')
        for palette in ('missing', 'focus', None):
            with self.subTest(palette=palette), self.assertRaisesRegex(ValueError, 'palette'):
                normalize(dict(raw, palette=palette) if palette else {k: v for k, v in raw.items() if k != 'palette'})

    def test_visual_guide_round_trips_as_actual_colors(self):
        guide = PLUGIN / 'skills/draw-research-figure/references/visual.md'
        scene = json.loads(re.search(r'```json\n(.*?)\n```', guide.read_text(encoding='utf-8'), re.S)[1])
        with TemporaryDirectory() as folder:
            source = Path(folder) / 'figure.json'
            source.write_text(json.dumps(scene), encoding='utf-8')
            files = render_figure(scene, source.with_suffix(''), ['drawio', 'pptx'])['files']
            for path in files.values():
                result = inspect_changes(source, path)
                self.assertEqual((result['issues'], result['changes']), ([], []))


class ReferenceTests(unittest.TestCase):
    def test_pairs_offer_paper_evidence_without_downloading_the_full_index(self):
        with patch('urllib.request.urlopen', side_effect=AssertionError('unexpected network access')):
            papers = set()
            for study in reference_search.STUDIES:
                rows = call_tool('search_references', {'study': study})['results']
                self.assertEqual(len(rows), 2)
                for row in rows:
                    self.assertTrue(row['figure'] and row['venue'] and row['year'])
                    self.assertTrue(row['pdf'].startswith('https://') and row['page'] > 0)
                    self.assertTrue(row['question'] and row['observe'] and row['avoid'])
                    self.assertIn('topconf-paper-figure-gallery/blob/main/images/', row['preview'])
                    papers.add(row['paper'])
            self.assertEqual(len(papers), 6)
            for args in (dict(study='unknown'), dict(study='paths', source='mechanisms'),
                         dict(study='paths', refresh=True)):
                with self.assertRaisesRegex(ValueError, 'study'):
                    reference_search.search_references(**args)

    def test_cache_keeps_search_terms_local_and_ranks_by_ratio(self):
        rows = [dict(id=str(n), w=n, h=100, image='images/a b.jpg', title='A short example',
                     paper='https://example.org', pdf_source='https://example.org/paper.pdf',
                     pattern='pipeline') for n in (150, 199, 300)]
        with TemporaryDirectory() as folder, patch.object(reference_search, 'CACHE', Path(folder)), \
                patch('urllib.request.urlopen', return_value=BytesIO(json.dumps(rows).encode())) as fetch:
            request = dict(query='EXAMPLE short', pattern='pipeline', aspect_ratio=2, limit=1)
            result = call_tool('search_references', request)
            self.assertEqual(reference_search.search_references(**request), result)
            fetch.assert_called_once()
            self.assertNotIn('EXAMPLE', fetch.call_args.args[0])
            self.assertEqual((result['indexed'], result['matched']), (3, 3))
            row, = result['results']
            self.assertEqual(row['id'], '199')
            self.assertEqual(row['pdf'], 'https://example.org/paper.pdf')
            self.assertTrue(row['preview'].endswith('images/a%20b.jpg'))

    def test_mechanism_search_uses_caption_and_crop_coordinates(self):
        row = dict(id='fig1', title='Study', caption='Two views', source_url='https://example.org',
                   layout_style='L09', visual_style='V02', figure_number='1', preview='fig.png',
                   crop_bbox=[20, 70, 320, 170], pdf_page=2, pdf_url='https://example.org/study.pdf')
        with patch.object(reference_search, '_index', return_value=[row]):
            result = reference_search.search_references(source='mechanisms', query='views', layout='L09', visual='V02')
            self.assertEqual(result['results'][0]['aspect_ratio'], 3)
            self.assertEqual(result['results'][0]['page'], 2)
            self.assertEqual(result['results'][0]['pdf'], row['pdf_url'])
            self.assertFalse(reference_search.search_references(source='mechanisms', visual='V01')['results'])
            with self.assertRaisesRegex(ValueError, 'mechanisms'):
                reference_search.search_references(layout='L01')
