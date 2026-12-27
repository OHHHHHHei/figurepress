"""End-to-end MCP response shape with and without the optional rasterizer."""

import base64
import importlib.util
import json
from pathlib import Path
import struct
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'plugin' / 'figurepress'))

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
