"""Decode native draw.io pages and inspect editable cells."""

import base64
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote
import zlib

from drawio_data import metadata
from selection import select
from xml_text import parse_xml, tag as _tag, child as _child


GEOMETRY = {'x': 'x', 'y': 'y', 'w': 'width', 'h': 'height'}


def read_page(source, page):
    return select_page(parse_xml(source.read_bytes()), page)


def select_page(doc, page):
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


def cells(model):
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


def style_map(style):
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


def label_field(outer, cell):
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


def _summary(ident, outer, cell):
    owner, key = label_field(outer, cell)
    label = owner.get(key, '')
    if label and 'html=1' in cell.get('style', '') and style_map(cell.get('style', '')).get('html') == '1':
        label = _Label().text(label)
    return dict(id=ident, parent=cell.get('parent'), label=label)


def describe(ident, outer, cell):
    style = cell.get('style', '')
    settings = style_map(style)
    tokens = style.split(';')
    for token in tokens:
        if token in ('ellipse', 'rhombus', 'triangle'):
            settings.setdefault('shape', token)
    owner, key = label_field(outer, cell)
    raw = owner.get(key, '')
    geometry = _child(cell, 'mxGeometry')
    box = {}
    if geometry is not None:
        box = {name: float(geometry.get(key, 0)) for name, key in GEOMETRY.items()}
        if geometry.get('relative') == '1':
            box['relative'] = True
    kind = 'vertex'
    if cell.get('edge') == '1':
        kind = 'edge'
    elif 'group' in tokens or settings.get('shape') == 'group':
        kind = 'group'
    # Keep inspection responses compact even for diagrams with embedded images and custom stencils.
    presentation = {key: value for key, value in settings.items()
                    if key not in ('image', 'fpStack', 'fpRoute', 'fpLink', 'fpPlotDataset', 'fpId', 'fpKind', 'fpRole')}
    if presentation.get('shape', '').startswith('stencil('):
        presentation['shape'] = 'stencil'
    meta = metadata(settings)
    if 'fpId' in settings or ident.startswith('n-'):
        meta['scene_id'] = unquote(settings['fpId']) if 'fpId' in settings else ident[2:]
    if 'fpKind' in settings:
        meta['scene_kind'] = settings['fpKind']
    label = _Label() if settings.get('html') == '1' else None
    result = {'id': ident, 'class': kind, 'label': label.text(raw) if label else raw,
              'geometry': box, 'parent': cell.get('parent'), 'style': presentation, **meta}
    if label and label.runs and '\n' not in result['label'] and (
            raw.startswith('<span style="white-space:pre">') or
            any(r['italic'] or 'script' in r for r in label.runs)):
        # Rich text edits replace the cell-wide italic flag with per-run styling.
        flags = settings.get('fontStyle', '')
        if flags.isdigit() and int(flags) & 2:
            for run in label.runs:
                run['italic'] = True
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
    _, model, _, pages, selected = read_page(source, page)
    selected_cells = select(cells(model), describe, 'cells', summary=_summary, ids=ids, query=query, fields=fields, compact=compact)
    return {'source': str(source), 'page': selected, 'pages': pages, **selected_cells}
