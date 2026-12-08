"""Inspect or patch cells in a native diagrams.net document."""

import base64
from html import escape
from html.parser import HTMLParser
import math
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from urllib.parse import quote, unquote
from xml.etree import ElementTree as ET
from xml.parsers import expat
import zlib

from xml_text import INVALID_XML_CHARS, normalize_newlines


_GEOMETRY = {'x': 'x', 'y': 'y', 'w': 'width', 'h': 'height'}
_STYLE_KEY = re.compile(r'[A-Za-z_][A-Za-z0-9_.-]*\Z')


def _xml(data):
    # Keep the original qualified names and xmlns declarations, including prefixes on user metadata.
    tree = ET.TreeBuilder(insert_comments=True, insert_pis=True)
    parser = expat.ParserCreate()
    parser.StartElementHandler = tree.start
    parser.EndElementHandler = tree.end
    parser.CharacterDataHandler = tree.data
    parser.CommentHandler = tree.comment
    parser.ProcessingInstructionHandler = tree.pi
    try:
        parser.Parse(data, True)
    except expat.ExpatError as exc:
        raise ValueError(f'invalid draw.io XML: {exc}') from exc
    return tree.close()


def _tag(node):
    return node.tag.rsplit(':', 1)[-1] if isinstance(node.tag, str) else ''


def _child(node, tag):
    return next((child for child in node if _tag(child) == tag), None)


def _read_page(source, page):
    doc = _xml(source.read_bytes())
    if _tag(doc) == 'mxGraphModel':
        if page not in (None, 'Page 1'):
            raise ValueError('page not found. Available page: Page 1')
        return doc, doc, None, ['Page 1'], 'Page 1'
    if _tag(doc) != 'mxfile':
        raise ValueError('expected a draw.io mxfile or mxGraphModel')
    pages = [node for node in doc if _tag(node) == 'diagram']
    if not pages:
        raise ValueError('draw.io file has no diagram pages')
    names = [node.get('name') or f'Page {index}' for index, node in enumerate(pages, 1)]
    if page is None:
        index = 0
    elif page not in names:
        raise ValueError(f'page {page!r} not found. Available pages: {", ".join(names)}')
    elif names.count(page) > 1:
        raise ValueError(f'multiple pages named {page!r}. Give the page a unique name in draw.io')
    else:
        index = names.index(page)
    diagram = pages[index]
    model = _child(diagram, 'mxGraphModel')
    if model is not None:
        return doc, model, None, names, names[index]
    try:
        data = base64.b64decode(''.join((diagram.text or '').split()), validate=True)
        model = _xml(unquote(zlib.decompress(data, -15).decode('utf-8'), errors='strict'))
    except (ValueError, zlib.error) as exc:
        raise ValueError(f'unreadable compressed draw.io page {names[index]!r}: {exc}') from exc
    if _tag(model) != 'mxGraphModel':
        raise ValueError(f'page {names[index]!r} does not contain an mxGraphModel')
    return doc, model, diagram, names, names[index]


def _cells(model):
    root = _child(model, 'root')
    if root is None:
        raise ValueError('draw.io page has no graph root')
    result = {}
    for outer in root:
        cell = outer if _tag(outer) == 'mxCell' else _child(outer, 'mxCell')
        if cell is None or '1' not in (cell.get('vertex'), cell.get('edge')):
            continue
        ident = outer.get('id') or cell.get('id')
        if not ident or ident in result:
            raise ValueError(f'expected a unique cell ID, found {ident!r}')
        result[ident] = outer, cell
    return result


def _style_map(style):
    return dict(token.split('=', 1) for token in style.split(';') if '=' in token)


class _PlainLabel(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.block_break = False

    def _block(self):
        if self.parts and not self.parts[-1].endswith('\n'):
            self.parts.append('\n')
            self.block_break = True

    def handle_starttag(self, tag, attrs):
        if tag == 'br':
            self.handle_data('\n')
        elif tag in ('p', 'div', 'li'):
            self._block()

    def handle_endtag(self, tag):
        if tag in ('p', 'div', 'li'):
            self._block()

    def handle_data(self, data):
        self.parts.append(data)
        self.block_break = False

    def text(self, html):
        self.feed(html)
        self.close()
        if self.block_break:
            self.parts.pop()
        return ''.join(self.parts)


def _label_field(outer, cell):
    if outer is not cell:
        for key in ('label', 'value'):
            if key in outer.attrib:
                return outer, key
        if 'value' not in cell.attrib:
            return outer, 'label'
    return cell, 'value'


def _describe(ident, outer, cell):
    style = cell.get('style', '')
    settings = _style_map(style)
    owner, key = _label_field(outer, cell)
    raw = owner.get(key, '')
    geometry = _child(cell, 'mxGeometry')
    box = {}
    if geometry is not None:
        box = {name: float(geometry.get(key, 0)) for name, key in _GEOMETRY.items()}
        if geometry.get('relative') == '1':
            box['relative'] = True
    kind = 'vertex'
    if cell.get('edge') == '1':
        kind = 'edge'
    elif 'group' in style.split(';') or settings.get('shape') == 'group':
        kind = 'group'
    # Keep inspection responses compact even for diagrams with embedded images and custom stencils.
    presentation = {key: value for key, value in settings.items() if key != 'image'}
    if presentation.get('shape', '').startswith('stencil('):
        presentation['shape'] = 'stencil'
    result = {'id': ident, 'class': kind, 'label': _PlainLabel().text(raw) if settings.get('html') == '1' else raw,
              'geometry': box, 'parent': cell.get('parent'), 'style': presentation}
    for key in ('source', 'target'):
        if key in cell.attrib:
            result[key] = cell.get(key)
    return result


def inspect_diagram(source, page=None) -> dict:
    """List editable cells and terminal IDs on the first page or a named page."""
    source = Path(source).expanduser().resolve()
    _, model, _, pages, selected = _read_page(source, page)
    return {'source': str(source), 'page': selected, 'pages': pages,
            'cells': [_describe(ident, *nodes) for ident, nodes in _cells(model).items()]}


def _set_style(cell, updates):
    if not isinstance(updates, dict):
        raise ValueError('style must map draw.io keys to values, or null to remove a key')
    if not updates:
        return
    tokens = cell.get('style', '').split(';')
    if tokens[-1] == '':
        tokens.pop()
    tokens = [token for token in tokens if '=' not in token or token.split('=', 1)[0] not in updates]
    for key, value in updates.items():
        if not isinstance(key, str) or not _STYLE_KEY.fullmatch(key):
            raise ValueError(f'invalid draw.io style key {key!r}')
        if value is None:
            continue
        if isinstance(value, bool):
            value = int(value)
        if not isinstance(value, (str, int, float)):
            raise ValueError(f'style {key} must be a string, number, boolean or null')
        value = str(value)
        if ';' in value or INVALID_XML_CHARS.search(value):
            raise ValueError(f'style {key} contains an invalid draw.io separator or XML character')
        tokens.append(f'{key}={value}')
    cell.set('style', ';'.join(tokens) + (';' if tokens else ''))


def _set_geometry(cell, change):
    geometry = _child(cell, 'mxGeometry')
    if geometry is None:
        prefix = cell.tag.rpartition(':')[0]
        tag = f'{prefix}:mxGeometry' if prefix else 'mxGeometry'
        geometry = ET.SubElement(cell, tag, {'as': 'geometry'})
    for key, attr in _GEOMETRY.items():
        if key not in change:
            continue
        value = change[key]
        if type(value) not in (int, float) or not math.isfinite(value) or (key in ('w', 'h') and value < 0):
            raise ValueError(f'{key} must be finite, and dimensions must be nonnegative')
        geometry.set(attr, str(value))


def _edit(change, cells):
    if not isinstance(change, dict) or not isinstance(change.get('id'), str):
        raise ValueError('each change needs a cell id string')
    ident = change['id']
    if ident not in cells:
        raise ValueError(f'cell {ident!r} not found on this page')
    unknown = change.keys() - _GEOMETRY.keys() - {'id', 'label', 'style', 'source', 'target'}
    if unknown or len(change) == 1:
        raise ValueError(f'{ident}: supply label, x, y, w, h, style, source or target')
    outer, cell = cells[ident]
    if 'style' in change:
        _set_style(cell, change['style'])
    if 'label' in change:
        label = change['label']
        if not isinstance(label, str) or INVALID_XML_CHARS.search(label):
            raise ValueError(f'{ident}: label must be XML-compatible text')
        label = normalize_newlines(label)
        if _style_map(cell.get('style', '')).get('html') == '1':
            label = escape(label, quote=False).replace('\n', '<br>')
        owner, key = _label_field(outer, cell)
        owner.set(key, label)
    if change.keys() & _GEOMETRY.keys():
        _set_geometry(cell, change)
    for terminal in ('source', 'target'):
        if terminal not in change:
            continue
        dest = change[terminal]
        if cell.get('edge') != '1' or not isinstance(dest, str) or dest not in cells or cells[dest][1].get('vertex') != '1':
            raise ValueError(f'{ident}: {terminal} must attach an edge to an existing vertex ID on this page')
        port = terminal + 'Port'
        if dest != cell.get(terminal) and port not in change.get('style', {}) and port in _style_map(cell.get('style', '')):
            _set_style(cell, {port: None})
        cell.set(terminal, dest)
    return ident


def edit_diagram(source, output, changes, page=None) -> dict:
    """Apply an ordered batch to one page and save the edited native .drawio file."""
    if not isinstance(changes, list) or not changes:
        raise ValueError('changes must be a nonempty list of cell edits')
    source = Path(source).expanduser().resolve()
    output = Path(output).expanduser().resolve()
    if output.suffix.lower() != '.drawio':
        raise ValueError('output must be a .drawio path')
    doc, model, compressed_page, _, selected = _read_page(source, page)
    cells = _cells(model)
    updated = list(dict.fromkeys(_edit(change, cells) for change in changes))
    if compressed_page is not None:
        model_xml = ET.tostring(model, encoding='unicode')
        escaped = quote(model_xml, safe="~()*!.'-").encode('ascii')
        compressor = zlib.compressobj(wbits=-15)
        compressed_page.text = base64.b64encode(compressor.compress(escaped) + compressor.flush()).decode('ascii')
    data = ET.tostring(doc, encoding='utf-8')
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent, prefix='.figurepress-') as folder:
        tmp = Path(folder) / 'edited.drawio'
        tmp.write_bytes(data)
        if output.exists():
            tmp.chmod(output.stat().st_mode)
        tmp.replace(output)
    return {'output': str(output), 'page': selected, 'updated': updated}
