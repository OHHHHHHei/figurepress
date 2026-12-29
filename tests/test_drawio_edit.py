import base64
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from urllib.parse import quote, unquote
from xml.etree import ElementTree as ET
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'plugin' / 'figurepress'))
from drawio_edit import edit_diagram, inspect_diagram


GRAPH = '''<mxGraphModel pageWidth="600" pageHeight="420"><root>
  <mxCell id="0"/><mxCell id="1" parent="0"/>
  <mxCell id="assembly" parent="1" vertex="1" style="group;"><mxGeometry x="20" y="30" width="240" height="150" as="geometry"/></mxCell>
  <object id="start" label="&lt;b&gt;Start &amp;amp; run&lt;/b&gt;&lt;br&gt;stage 1" limit="5">
    <mxCell parent="assembly" vertex="1" style="rounded;html=1;fillColor=#ffffff;spacing=6;">
      <mxGeometry x="5" y="10" width="100" height="40" as="geometry"/>
    </mxCell>
  </object>
  <mxCell id="end" parent="assembly" vertex="1" value="End"><mxGeometry x="130" y="60" width="60" height="40" as="geometry"/></mxCell>
  <mxCell id="link" edge="1" parent="assembly" source="start" target="end" style="endArrow=block;exitX=1;entryX=0;">
    <mxGeometry relative="1" as="geometry"><Array as="points"><mxPoint x="110" y="25"/></Array></mxGeometry>
  </mxCell>
</root></mxGraphModel>'''


def compressed(graph):
    codec = zlib.compressobj(wbits=-15)
    contents = codec.compress(quote(graph).encode('ascii')) + codec.flush()
    return base64.b64encode(contents).decode('ascii')


def page_xml(page):
    if len(page):
        return page[0]
    return ET.fromstring(unquote(zlib.decompress(base64.b64decode(page.text), -15).decode('utf-8')))


class DrawioEditTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.source = self.root / 'original.drawio'
        self.output = self.root / 'edited.drawio'

    def test_formula_keeps_cell_wide_italics_after_edit(self):
        self.source.write_text(GRAPH.replace('value="End"', 'style="text;html=1;fontStyle=3;" '
                                             'value="p&lt;sub&gt;t&lt;/sub&gt;"'))
        runs = inspect_diagram(self.source, ids=['end'])['cells'][0]['runs']
        self.assertEqual(runs, [dict(text='p', italic=True), dict(text='t', italic=True, script='sub')])
        edit_diagram(self.source, self.output, [dict(id='end', runs=runs)])
        cell = inspect_diagram(self.output, ids=['end'])['cells'][0]
        self.assertEqual(cell['runs'], runs)
        self.assertEqual(cell['style']['fontStyle'], '1')  # Bold stays on the cell.

    def test_batch_changes_only_selected_cells_and_page(self):
        other_page = compressed(GRAPH)
        for use_compression in (False, True):
            with self.subTest(compressed=use_compression):
                diagram = compressed(GRAPH) if use_compression else GRAPH
                self.source.write_text(f'<mxfile xmlns:m="urn:metrology" m:units="px"><diagram id="p1" name="Flow">{diagram}</diagram>'
                                       f'<diagram id="p2" name="Settings">{other_page}</diagram></mxfile>', encoding='utf-8')
                original = inspect_diagram(self.source)
                cells = {cell['id']: cell for cell in original['cells']}
                self.assertEqual(original['pages'], ['Flow', 'Settings'])
                self.assertEqual(cells['assembly']['class'], 'group')
                self.assertEqual(cells['start']['label'], 'Start & run\nstage 1')
                self.assertEqual(cells['start']['parent'], 'assembly')
                self.assertEqual((cells['link']['source'], cells['link']['target']), ('start', 'end'))
                result = edit_diagram(self.source, self.output, [
                    {'id': 'start', 'x': 39, 'label': 'A < B & Δ\n第二组', 'style': {'fillColor': '#ddeecc'}},
                    {'id': 'end', 'w': 75, 'label': '100%\nready'}, {'id': 'start', 'y': 22.5}], page='Flow')
                self.assertEqual(result['updated'], ['start', 'end'])
                after = {c['id']: c for c in inspect_diagram(self.output)['cells']}
                self.assertEqual(after['start']['geometry'], {'x': 39, 'y': 22.5, 'w': 100, 'h': 40})
                self.assertEqual(after['start']['label'], 'A < B & Δ\n第二组')
                self.assertEqual(after['start']['style']['spacing'], '6')
                self.assertEqual(after['start']['style']['fillColor'], '#ddeecc')
                self.assertEqual(after['end']['label'], '100%\nready')
                self.assertEqual(after['end']['geometry']['w'], 75)
                self.assertEqual(after['link'], cells['link'])
                self.assertEqual(inspect_diagram(self.source), original)
                root = ET.parse(self.output).getroot()
                self.assertEqual(root.get('{urn:metrology}units'), 'px')
                self.assertEqual(root[1].text, other_page)
                self.assertEqual(len(root[0]), 0 if use_compression else 1)
                graph = page_xml(root[0])
                obj = graph.find('./root/object')
                self.assertEqual(obj.get('limit'), '5')
                self.assertEqual(obj.get('label'), 'A &lt; B &amp; Δ<br>第二组')
                self.assertEqual(obj.find('mxCell').get('style').split(';')[0], 'rounded')
                points = graph.findall('./root/mxCell[@id="link"]/mxGeometry/Array/mxPoint')
                self.assertEqual([(p.get('x'), p.get('y')) for p in points], [('110', '25')])

    def test_other_named_page_and_reattach(self):
        first = compressed(GRAPH)
        second = GRAPH.replace('source="start" target="end"', 'source="start" target="start"').replace('endArrow=block;', 'targetPort=start-port;endArrow=block;')
        self.source.write_text(f'<mxfile><diagram name="First">{first}</diagram><diagram name="Second">{second}</diagram></mxfile>', encoding='utf8')
        edit_diagram(self.source, self.source, [{'id': 'link', 'target': 'end', 'style': {'endArrow': 'open', 'exitX': None}}], 'Second')
        edge = next(c for c in inspect_diagram(self.source, 'Second')['cells'] if c['class'] == 'edge')
        self.assertEqual((edge['source'], edge['target']), ('start', 'end'))
        self.assertEqual(edge['style'], {'endArrow': 'open', 'entryX': '0'})
        self.assertEqual(ET.parse(self.source).getroot()[0].text, first)

    def test_invalid_batch_preserves_source_and_existing_output(self):
        self.source.write_text(GRAPH, encoding='utf8')
        self.output.write_text('existing output', encoding='utf8')
        for invalid in ({'id': 'unknown', 'x': 10}, {'id': 'link', 'target': 'unknown'}, {'id': 'end', 'style': {'fontColor': 'red;html=1'}},
                        {'id': 'start', 'x': 'left'}, {'id': 'start', 'h': -1}, {'id': 'link', 'label': '\x00'}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                edit_diagram(self.source, self.output, [{'id': 'start', 'x': 100}, invalid])
        self.assertEqual(self.output.read_text(encoding='utf8'), 'existing output')
        self.assertEqual(self.source.read_text(encoding='utf8'), GRAPH)

    def test_namespaced_model_and_wrapped_value(self):
        self.source.write_text('<d:mxGraphModel xmlns:d="urn:drawio"><d:root><object id="signal" value="E">'
                               '<d:mxCell vertex="1" parent="layer"/></object></d:root></d:mxGraphModel>', encoding='utf8')
        edit_diagram(self.source, self.source, [{'id': 'signal', 'label': 'E\n= 0', 'x': 8}])
        node = inspect_diagram(self.source)['cells'][0]
        self.assertEqual((node['label'], node['geometry']['x']), ('E\n= 0', 8))
        doc = ET.parse(self.source).getroot()
        self.assertIsNotNone(doc.find('.//{urn:drawio}mxGeometry'))
        self.assertEqual(doc.find('.//object').get('value'), 'E\n= 0')


if __name__ == '__main__':
    unittest.main()
