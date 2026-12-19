"""Editable data round trips without PowerPoint, Excel or draw.io Desktop."""

from io import BytesIO
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from xml.etree import ElementTree as ET
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'plugin' / 'figurepress'))
from render import render_figure
from server import call_tool


class LinkedDataTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.scene = dict(width=600, height=300, datasets={'rain': dict(labels=['A', 'B'], values=[6.2, 9.1])},
                          items=[dict(id='table', kind='table', x=10, y=20, w=200, h=180, dataset='rain'),
                                 dict(id='bars', kind='chart', x=260, y=15, w=300, h=240, dataset='rain'),
                                 dict(id='total', kind='text', x=10, y=220, w=120, h=40, dataset='rain', index=1)])
        self.files = render_figure(self.scene, Path(tmp.name)/'sample', ['pptx', 'drawio'])['files']

    def edit(self, fmt, *changes):
        path = self.files[fmt]
        return call_tool('edit_'+fmt, dict(source=path, output=path, changes=list(changes)))

    def inspect(self, fmt, **options):
        result = call_tool('inspect_'+fmt, dict(source=self.files[fmt], **options))
        return result['shapes' if fmt == 'pptx' else 'cells']

    def check(self, fmt):
        return call_tool('validate_figure', dict(source=self.files[fmt], checks=['dataset_mismatch']))['issues']

    def test_table_edit_updates_both_pptx_data_sources(self):
        self.edit('pptx', dict(id='2', cells=[dict(row=2, column=2, label='8.8')]))
        self.assertEqual(self.inspect('pptx', ids=['4'])[0]['label'], '8.8')
        with ZipFile(self.files['pptx']) as deck:
            chart = ET.fromstring(deck.read('ppt/charts/chart3.xml'))
            self.assertEqual(chart.find('.//{*}numCache/{*}pt/{*}v').text, '8.8')
            with ZipFile(BytesIO(deck.read('ppt/embeddings/data3.xlsx'))) as book:
                sheet = ET.fromstring(book.read('xl/worksheets/sheet1.xml'))
                self.assertEqual(sheet.find('.//{*}c[@r="B2"]/{*}v').text, '8.8')
        self.assertEqual(self.check('pptx'), [])

    def test_drawio_table_edit_rescales_chart_and_updates_label(self):
        before = self.inspect('drawio', ids=['p-bar-0-bars'])[0]['geometry']['h']
        self.edit('drawio', dict(id='p-r1c1-table', label='8.8'))
        bar, label, total = self.inspect('drawio', ids=['p-bar-0-bars', 'p-value-0-bars', 'n-total'])
        self.assertGreater(bar['geometry']['h'], before)
        self.assertEqual([label['label'], total['label']], ['8.8', '8.8'])
        self.assertEqual(self.check('drawio'), [])

    def test_chart_batch_and_compact_query(self):
        for fmt, chart in [('pptx', '3'), ('drawio', 'n-bars')]:
            self.edit(fmt, dict(id=chart, data=[dict(index=1, label='West', value=0)]))
            self.assertEqual(self.check(fmt), [])
            selected = self.inspect(fmt, query='west', fields=['id'], compact=True)
            expected = [['2']] if fmt == 'pptx' else [['p-r1c0-table'], ['p-label-0-bars']]
            self.assertEqual(selected, expected)
            self.assertEqual(self.inspect(fmt, fields=['label'])[-1], {'label': '0'})

    def test_report_external_edit_and_repair(self):
        path = Path(self.files['drawio'])
        doc = ET.parse(path)
        doc.find('.//mxCell[@id="p-value-0-bars"]').set('value', '7.2')
        doc.write(path, encoding='utf-8')
        issue, = self.check('drawio')
        self.assertEqual((issue['dataset'], issue['index'], issue['field']), ('rain', 1, 'value'))
        self.edit('drawio', dict(id='n-total', label='8.5'))
        self.assertEqual(self.check('drawio'), [])

    def test_drawio_missing_component_and_distorted_bar(self):
        self.edit('drawio', dict(id='p-bar-0-bars', h=1))
        self.assertEqual(self.check('drawio')[0]['ids'], ['p-bar-0-bars'])
        path = Path(self.files['drawio'])
        doc = ET.parse(path)
        doc.find('.//root').remove(doc.find('.//mxCell[@id="p-value-0-bars"]'))
        doc.write(path, encoding='utf-8')
        self.assertIn('value-0', self.check('drawio')[0]['suggestion'])

    def test_category_swap_duplicate_parts_and_wrong_binding_count(self):
        self.edit('drawio', dict(id='n-bars', x=240))
        self.assertEqual(self.check('drawio'), [])
        with self.assertRaisesRegex(ValueError, 'count'):
            self.edit('drawio', dict(id='n-bars', bind=dict(dataset='rain', role='chart', count=1)))
        changes = []
        for field in ('bar', 'value'):
            left, right = self.inspect('drawio', ids=[f'p-{field}-{i}-bars' for i in range(2)])
            changes.extend([dict(id=left['id'], x=right['geometry']['x']),
                            dict(id=right['id'], x=left['geometry']['x'])])
        self.edit('drawio', *changes)
        self.assertEqual({issue['ids'][0] for issue in self.check('drawio')}, {c['id'] for c in changes})
        path = Path(self.files['drawio'])
        doc = ET.parse(path)
        clone = ET.fromstring(ET.tostring(doc.find('.//mxCell[@id="p-bar-1-bars"]')))
        clone.set('id', 'copy')
        doc.find('.//root').append(clone)
        doc.write(path, encoding='utf-8')
        self.assertIn(['copy'], [issue['ids'] for issue in self.check('drawio')])

    def test_rebind_after_workbook_and_metadata_loss(self):
        from xml_text import parse_xml, tag
        path = Path(self.files['pptx'])
        with ZipFile(path) as deck:
            parts = {k: deck.read(k) for k in deck.namelist() if not k.endswith('.xlsx')}
        for name in ('ppt/slides/slide1.xml', 'ppt/charts/chart3.xml', 'ppt/charts/_rels/chart3.xml.rels'):
            doc = parse_xml(parts[name])
            for parent in doc.iter():
                for node in list(parent):
                    if tag(node) in ('extLst', 'externalData', 'Relationship'):
                        parent.remove(node)
            parts[name] = ET.tostring(doc, encoding='utf-8')
        with ZipFile(path, 'w') as deck:
            for name, data in parts.items():
                deck.writestr(name, data)
        args = dict(source=str(path), checks=['dataset_mismatch'])
        self.assertEqual(call_tool('validate_figure', args)['data_status'], 'unverifiable')
        self.edit('pptx', dict(id='2', bind=dict(dataset='rain', role='table', count=2)),
                  dict(id='3', bind=dict(dataset='rain', role='chart', count=2)))
        self.edit('pptx', dict(id='2', cells=[dict(row=2, column=2, label='8.8')]))
        chart = self.inspect('pptx', ids=['3'])[0]['data']
        self.assertEqual(chart['values'][0], '8.8')
        self.assertEqual(chart['values'], chart['workbook']['values'])
        self.assertEqual(call_tool('validate_figure', args)['data_status'], 'consistent')

    def test_invalid_and_conflicting_input_leave_original_unchanged(self):
        for fmt, chart, total in [('pptx', '3', '4'), ('drawio', 'n-bars', 'n-total')]:
            with self.assertRaisesRegex(ValueError, 'conflicting'):
                self.edit(fmt, dict(id=chart, data=[dict(index=1, value=7)]), dict(id=total, label='8'))
            with self.assertRaisesRegex(ValueError, 'nonnegative'):
                self.edit(fmt, dict(id=total, label='-5'))
            self.assertEqual(self.inspect(fmt, ids=[total])[0]['label'], '6.2')
