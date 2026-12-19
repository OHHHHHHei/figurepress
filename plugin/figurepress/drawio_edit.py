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
import zlib

from selection import batches, select
from fields import _point
from scene import _text_runs
from vector_export import _mx_label
from xml_text import INVALID_XML_CHARS, normalize_newlines, parse_xml, tag as _tag, child as _child


_GEOMETRY = {'x': 'x', 'y': 'y', 'w': 'width', 'h': 'height'}
_ROUTE = {'sourcePoint', 'targetPoint', 'via', 'control'}
_STYLE_KEY = re.compile(r'[A-Za-z_][A-Za-z0-9_.-]*\Z')


def _read_page(source, page):
    return _page(parse_xml(source.read_bytes()), page)


def _page(doc, page):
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
        model = parse_xml(unquote(zlib.decompress(data, -15).decode('utf-8'), errors='strict'))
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


class _Label(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.runs = []
        self.inline = set()
        self.block_break = False

    def _block(self):
        if self.parts and not self.parts[-1].endswith('\n'):
            self.parts.append('\n')
            self.block_break = True

    def handle_starttag(self, tag, attrs):
        if tag in ('i', 'sub', 'sup'):
            self.inline.add(tag)
        elif tag == 'br':
            self.handle_data('\n')
        elif tag in ('p', 'div', 'li'):
            self._block()

    def handle_endtag(self, tag):
        self.inline.discard(tag)
        if tag in ('p', 'div', 'li'):
            self._block()

    def handle_data(self, data):
        self.parts.append(data)
        run = {'text': data, 'italic': 'i' in self.inline}
        if 'sub' in self.inline or 'sup' in self.inline:
            run['script'] = 'sub' if 'sub' in self.inline else 'super'
        self.runs.append(run)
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


def _edge_geometry(geometry, curved):
    def xy(point):
        return [float(point.get(axis, 0)) for axis in ('x', 'y')]

    route = {}
    for child in geometry:
        role = child.get('as')
        if _tag(child) == 'mxPoint' and role in ('sourcePoint', 'targetPoint'):
            route[role] = xy(child)
        elif _tag(child) == 'Array' and role == 'points':
            points = [xy(p) for p in child if _tag(p) == 'mxPoint']
            if curved and len(points) == 1:
                route['control'] = points[0]
            elif points:
                route['via'] = points
    return route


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
    label = _Label() if settings.get('html') == '1' else None
    result = {'id': ident, 'class': kind, 'label': label.text(raw) if label else raw,
              'geometry': box, 'parent': cell.get('parent'), 'style': presentation}
    if label and raw.startswith('<span style="white-space:pre">') and label.runs:
        result['runs'] = label.runs
    if kind == 'edge' and geometry is not None:
        box.update(_edge_geometry(geometry, settings.get('curved') == '1'))
    for key in ('source', 'target'):
        if key in cell.attrib:
            result[key] = cell.get(key)
    return result


def inspect_diagram(source, page=None, ids=None, *, query=None, fields=None, compact=False) -> dict:
    """List editable cells and terminal IDs on the first page or a named page."""
    source = Path(source).expanduser().resolve()
    _, model, _, pages, selected = _read_page(source, page)
    selected_cells = select(_cells(model), _describe, 'cells', ids=ids, query=query, fields=fields, compact=compact)
    return {'source': str(source), 'page': selected, 'pages': pages, **selected_cells}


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


def _append(parent, tag, **attributes):
    prefix = parent.tag.rpartition(':')[0]
    return ET.SubElement(parent, f'{prefix}:{tag}' if prefix else tag, attributes)


def _route(cell, geometry, change):
    if cell.get('edge') != '1':
        raise ValueError('route points require an edge')
    for terminal, port in (('source', 'exit'), ('target', 'entry')):
        role = terminal + 'Point'
        if terminal not in change and role not in change:
            continue
        for child in list(geometry):
            if _tag(child) == 'mxPoint' and child.get('as') == role:
                geometry.remove(child)
        if role in change:
            if terminal in change:
                raise ValueError(f'choose {terminal} or {role}')
            x, y = _point(change[role], role)
            cell.attrib.pop(terminal, None)
            _set_style(cell, {terminal + 'Port': None, **{port+k: None for k in ('X', 'Y', 'Dx', 'Dy', 'Perimeter')}})
            _append(geometry, 'mxPoint', x=str(x), y=str(y), **{'as': role})
    if 'via' in change or 'control' in change:
        curved = 'control' in change
        if curved and 'via' in change:
            raise ValueError('choose via or control')
        points = [change['control']] if curved else change['via']
        if not isinstance(points, list):
            raise ValueError('via must be an array of points')
        for child in list(geometry):
            if _tag(child) == 'Array' and child.get('as') == 'points':
                geometry.remove(child)
        _set_style(cell, {'curved': 1 if curved else None})
        if points:
            array = _append(geometry, 'Array', **{'as': 'points'})
            for point in points:
                x, y = _point(point, 'route point')
                _append(array, 'mxPoint', x=str(x), y=str(y))


def _set_geometry(cell, change):
    geometry = _child(cell, 'mxGeometry')
    if geometry is None:
        geometry = _append(cell, 'mxGeometry', **{'as': 'geometry'})
        if cell.get('edge') == '1':
            geometry.set('relative', '1')
    if change.keys() & (_ROUTE | {'source', 'target'}):
        _route(cell, geometry, change)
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
    unknown = change.keys() - _GEOMETRY.keys() - _ROUTE - {'id', 'label', 'runs', 'style', 'source', 'target'}
    if unknown or len(change) == 1:
        raise ValueError(f'{ident}: supply a supported label, runs, geometry, style, terminal or route change')
    outer, cell = cells[ident]
    if 'style' in change:
        _set_style(cell, change['style'])
    if 'runs' in change:
        if 'label' in change:
            raise ValueError(f'{ident}: choose label or runs')
        # draw.io's cell-wide italic bit would override upright segments.
        flag = _style_map(cell.get('style', '')).get('fontStyle', '0')
        font_style = int(flag) if flag.isdigit() else 0
        runs = _text_runs(change['runs'], bool(font_style & 2))
        _set_style(cell, {'html': 1, 'fontStyle': font_style & ~2})
        owner, key = _label_field(outer, cell)
        owner.set(key, _mx_label({'runs': runs}))
    elif 'label' in change:
        label = change['label']
        if not isinstance(label, str) or INVALID_XML_CHARS.search(label):
            raise ValueError(f'{ident}: label must be XML-compatible text')
        label = normalize_newlines(label)
        if _style_map(cell.get('style', '')).get('html') == '1':
            label = escape(label, quote=False).replace('\n', '<br>')
        owner, key = _label_field(outer, cell)
        owner.set(key, label)
    if change.keys() & (_GEOMETRY.keys() | _ROUTE | {'source', 'target'}):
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
    """Apply ordered edits across pages and save the edited native .drawio file."""
    if not isinstance(changes, list) or not changes:
        raise ValueError('changes must be a nonempty list of cell edits')
    source = Path(source).expanduser().resolve()
    output = Path(output).expanduser().resolve()
    if output.suffix.lower() != '.drawio':
        raise ValueError('output must be a .drawio path')
    doc = parse_xml(source.read_bytes())
    if page is None and _tag(doc) == 'mxfile':
        first = _child(doc, 'diagram')
        if first is not None:
            page = first.get('name') or 'Page 1'
    results = []
    for name, edits in batches(changes, 'page', page).items():
        _, model, compressed_page, _, selected = _page(doc, name)
        cells = _cells(model)
        updated = list(dict.fromkeys(_edit(change, cells) for change in edits))
        results.append({'page': selected, 'updated': updated})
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
    return {'output': str(output), **(results[0] if len(results) == 1 else {'pages': results})}
