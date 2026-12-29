"""End-to-end MCP response shape with and without the optional rasterizer."""

import base64
import importlib.util
from io import BytesIO
import json
from pathlib import Path
import struct
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'plugin' / 'figurepress'))

from api import normalize_formats
from server import handle


def call(name, **args):
    return handle(dict(jsonrpc='2.0', id=1, method='tools/call', params=dict(name=name, arguments=args)))['result']


def read_image(reply):
    info, image = reply['content']
    if info['type'] != 'text' or (image['type'], image['mimeType']) != ('image', 'image/png'):
        raise AssertionError('expected JSON text followed by a PNG')
    return json.loads(info['text']), base64.b64decode(image['data'])


class MCPReviewTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name).resolve()
        self.stem = str(self.folder / 'figure')
        self.scene = dict(width=1800, height=500, items=[
            dict(kind='text', id='name', text='Long label', x=20, y=12, w=13, h=19)])

    def test_mcp_boundary_rejects_missing_and_unknown_arguments(self):
        self.assertTrue(call('import_figure', output=self.stem)['isError'])
        self.assertTrue(call('figurepress_bootstrap', extra=True)['isError'])
        self.assertEqual(normalize_formats(['drawio', 'drawio', 'pptx']), ['drawio', 'pptx'])
        with self.assertRaises(ValueError):
            normalize_formats(['unknown'])

    def test_swapped_labels_pass_global_search_but_fail_id_checks(self):
        scene = json.loads((ROOT / 'examples/edge-filter.json').read_text())
        expected = {'before-a-weight': '0.12', 'before-b-weight': '0.74'}
        args = dict(scene=scene, required_text=list(expected.values()), expected_labels=expected)
        result = call('validate_figure', **args, checks=['label_mismatch'])
        self.assertEqual(json.loads(result['content'][0]['text'])['counts'], {})
        scene['overrides'] = {key: {'text': value} for key, value in zip(expected, reversed(list(expected.values())))}
        result = call('render_figure', **args, output=self.stem, formats=['drawio'], inline_preview=False)
        review = json.loads(result['content'][0]['text'])['review']
        self.assertEqual(review['counts'], {'label_mismatch': 2})
        self.assertEqual(review['issues'][0]['ids'], ['before-a-weight'])
        self.assertEqual(review['issues'][0]['actual'], '0.74')
        native = str(self.folder / 'figure.drawio')
        result = call('validate_figure', source=native, expected_labels={'n-before-a-weight': '0.74', 'lost': 'B'})
        issues = json.loads(result['content'][0]['text'])['issues']
        self.assertEqual([item['ids'] for item in issues if item['code'] == 'label_mismatch'], [['lost']])
        for bad in ([], {}, {'name': 0.12}, {'name': ' '}):
            self.assertTrue(call('validate_figure', scene=scene, expected_labels=bad)['isError'])

    def test_optional_reference_images_keep_result_order_and_metadata(self):
        rows = [dict(id=str(i), title='Example', paper='paper', image=f'{i}.png',
                     pattern='conceptual', w=100, h=100) for i in range(5)]
        with patch('reference_search._index', return_value=rows), patch('reference_search._thumbnail') as fetch:
            result = call('search_references', limit=5)
            fetch.assert_not_called()
            self.assertEqual(len(result['content']), 1)
            fetch.side_effect = [b'first', OSError('offline'), b'third']
            info, first, third = call('search_references', limit=5, inline_preview=True)['content']
            self.assertEqual(fetch.call_count, 3)
            self.assertEqual(base64.b64decode(first['data']), b'first')
            self.assertEqual(base64.b64decode(third['data']), b'third')
            rows = json.loads(info['text'])['results']
            self.assertEqual([r.get('image_index') for r in rows], [1, None, 2, None, None])
            self.assertIn('offline', rows[1]['preview_unavailable'])

    def test_print_conditions_and_contrast_survive_native_export(self):
        scene = dict(width=480, height=140, items=[
            dict(kind='text', id='light', x=20, y=20, w=155, h=40, text='T ≤ 2.5', textColor='#FFFFFF'),
            dict(kind='rect', id='panel', x=240, y=10, w=200, h=70, fill='#112233'),
            dict(kind='text', id='dark', x=250, y=20, w=155, h=40, text='T > 2', textColor='#FFFFFF')])
        args = dict(required_text=['T ≤ 2', 'T > 2', 'T ≥ 2'])
        reply = call('render_figure', scene=scene, output=self.stem, formats=['pptx', 'drawio'],
                     inline_preview=False, **args)
        result = json.loads(reply['content'][0]['text'])
        reports = [result['review']]
        for source in result['files'].values():
            reply = call('validate_figure', source=source, checks=['low_contrast'], **args)
            reports.append(json.loads(reply['content'][0]['text']))
        for report in reports:
            self.assertEqual(report['counts'], {'missing_text': 2, 'low_contrast': 1})
            self.assertEqual([issue.get('expected') for issue in report['issues']], ['T ≤ 2', 'T ≥ 2', None])
            self.assertEqual(report['issues'][-1]['ratio'], 1)

    @unittest.skipUnless(importlib.util.find_spec('PIL') and importlib.util.find_spec('resvg'), 'optional rendering')
    def test_grayscale_preview_includes_literal_colors(self):
        from PIL import Image
        scene = dict(width=200, height=120, items=[
            dict(kind='rect', id='red', x=0, y=0, w=150, h=100, fill='#CC2200')])
        source = self.folder / 'red.json'
        source.write_text(json.dumps(scene))
        _, png = read_image(call('render_preview', source=str(source), output=self.stem+'.png', width=200,
                                 grayscale=True))
        with Image.open(BytesIO(png)) as image:
            self.assertEqual(len(set(image.convert('RGB').getpixel((50, 50)))), 1)
        self.assertEqual(json.loads(source.read_text()), scene)

    def test_inline_preview_is_optional_and_print_issues_are_actionable(self):
        with patch('mcp_review.png_from_svg') as rasterize:
            reply = call('render_figure', scene=self.scene, output=self.stem, formats=['svg'],
                         target_width_mm=85, inline_preview=False)
            rasterize.assert_not_called()
        text, = reply['content']
        report = json.loads(text['text'])['review']
        self.assertEqual(report['counts'], {'small_text': 1, 'text_overflow': 1})
        self.assertEqual(report['issues'][0]['ids'], ['name'])
        for options in [dict(target_width_mm=-1), dict(inline_preview=1)]:
            result = call('render_figure', scene=self.scene, output=self.stem, **options)
            self.assertTrue(result['isError'])

    def test_render_and_review_use_visible_bounds(self):
        scene = dict(width=200, height=100, items=[
            dict(id='rotated', kind='rect', x=20, y=10, w=120, h=20, rotation=90),
            dict(id='inside', kind='rect', x=125, y=-10, w=20, h=60, rotation=90),
            dict(id='curve', kind='line', x1=20, y1=40, x2=160, y2=40, control=[90, 140])])
        reply = call('render_figure', scene=scene, output=self.stem, formats=['svg'], inline_preview=False)
        result = json.loads(reply['content'][0]['text'])
        self.assertEqual(result['outside_canvas'], ['rotated'])
        check = call('validate_figure', scene=scene, checks=['outside_canvas'])
        for report in (result['review'], json.loads(check['content'][0]['text'])):
            self.assertEqual([i['ids'] for i in report['issues'] if i['code'] == 'outside_canvas'], [['rotated']])

    def test_missing_renderer_keeps_the_editable_file(self):
        with patch('mcp_review.png_from_svg', side_effect=RuntimeError('missing resvg')):
            reply = call('render_figure', scene=self.scene, output=self.stem, formats=['drawio'])
        text, = reply['content']
        data = json.loads(text['text'])
        self.assertIn('resvg', data['review']['preview_unavailable'])
        self.assertTrue(Path(data['files']['drawio']).exists())

    @unittest.skipUnless(importlib.util.find_spec('resvg'), 'optional resvg')
    def test_picture_returned_without_extra_files_and_after_edits(self):
        source = self.folder / 'source.json'
        source.write_text(json.dumps(self.scene))
        data, png = read_image(call('render_figure', scene_path=str(source), output=self.stem, formats=['pptx']))
        self.assertEqual(data['review']['preview'], 'scene')
        self.assertEqual(struct.unpack('>II', png[16:24]), (1120, 311))
        self.assertEqual(sorted(p.suffix for p in self.folder.iterdir()), ['.json', '.pptx'])
        data, revised = read_image(call('edit_scene', source=str(source), output=self.stem,
                                       changes=[dict(id='name', w=150, text='Corrected')], formats=['svg']))
        self.assertEqual(data['review']['counts'], {})
        self.assertNotEqual(png, revised)
        info, preview = read_image(call('render_preview', source=data['files']['json'], width=600,
                                        output=self.stem+'.png'))
        self.assertEqual(info['width'], 600)
        self.assertEqual(preview, Path(info['output']).read_bytes())
