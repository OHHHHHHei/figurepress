"""Small native edits and geometry checks shared by both file formats."""

import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'plugin' / 'figurepress'))
from document_view import crop_area, document_view
from quality import validate_figure
from render import render_figure
from server import call_tool


class GeometryRoundTripTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.stem = Path(tmp.name)/'sample'

    def test_obstacle_and_endpoint_moves_preserve_manual_path(self):
        nodes = [dict(kind='rect', id=i, x=x, y=110, w=80, h=40)
                 for i, x in [('A', 20), ('B', 405), ('wall', 220)]]
        auto = {'kind': 'line', 'id': 'auto', 'from': 'A', 'to': 'B', 'route': 'orthogonal'}
        manual = dict(kind='line', id='manual', x1=10, y1=210, x2=485, y2=210, via=[[160, 225]])
        scene = dict(width=520, height=270, items=[*nodes, auto, manual])
        files = render_figure(scene, self.stem, ['pptx', 'drawio'])['files']
        for fmt, path in files.items():
            wall, target, edge = ('4', '3', '5') if fmt == 'pptx' else ('n-wall', 'n-B', 'n-auto')
            for ident, y, bent in [(wall, 94, True), (wall, 20, False), (wall, 110, True), (target, 160, True)]:
                edit = dict(source=path, output=path, changes=[dict(id=ident, y=y)])
                result = call_tool('edit_'+fmt, edit)
                self.assertEqual(result['adjusted_connectors'], [edge])
                line, fixed = document_view(path)['items'][-2:]
                self.assertEqual(bool(line.get('via')), bent)
                self.assertEqual(fixed['via'], [(160, 225)])
                self.assertEqual(validate_figure(source=path, checks=['edge_crossing', 'detached_endpoint'])['issues'], [])

    def test_stack_annotation_survives_export(self):
        scene = json.loads((ROOT/'examples/components.json').read_text(encoding='utf-8'))
        for path in render_figure(scene, self.stem, ['pptx', 'drawio', 'svg'])['files'].values():
            self.assertEqual(validate_figure(source=path, checks=['overlap'])['issues'], [])

    def test_overflow_reports_table_position(self):
        scene = dict(width=400, height=200, items=[
            dict(kind='table', id='t', x=10, y=10, w=250, h=120, rows=[['A', 'B'], ['Station '*20, '1']])])
        path = render_figure(scene, self.stem, ['pptx'])['files']['pptx']
        for args in [dict(scene=scene), dict(source=path)]:
            issue, = validate_figure(checks=['text_overflow'], **args)['issues']
            self.assertEqual((issue['row'], issue['column']), (2, 1))

    def test_crop_uses_rotated_shape_extent(self):
        scene = dict(width=480, height=300, items=[dict(kind='rect', id='r', x=180, y=130, w=160, h=20)])
        path = render_figure(scene, self.stem, ['pptx'])['files']['pptx']
        rotated = self.stem.with_name('rotated.pptx')
        with ZipFile(path) as src, ZipFile(rotated, 'w') as dest:
            for name in src.namelist():
                data = src.read(name)
                if name == 'ppt/slides/slide1.xml':
                    data = data.replace(b'<p:spPr><a:xfrm>', b'<p:spPr><a:xfrm rot="5400000">')
                dest.writestr(name, data)
        self.assertEqual(crop_area(document_view(rotated), None, ['2'], 0), (250, 60, 270, 220))
