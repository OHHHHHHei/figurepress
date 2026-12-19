"""Read and update FigurePress links without replacing chart or workbook formatting."""

from io import BytesIO
import posixpath
from urllib.parse import unquote
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from data_bindings import key, updates_for
from pptx_export import OBJECT_URI
from pptx_format import plain_text, set_text
from xml_text import child, parse_xml, tag


_SHEET = 'xl/worksheets/sheet1.xml'


def metadata(el):
    nv = next((n for n in el if tag(n).startswith('nv')), None)
    extensions = child(nv, 'cNvPr', 'extLst')
    if extensions is None:
        return {}
    for ext in extensions:
        if ext.get('uri') != OBJECT_URI:
            continue
        obj = child(ext, 'object')
        attrs = dict(obj.items())
        result = {'stack': attrs.pop('stack')} if 'stack' in attrs else {}
        if 'dataset' in attrs:
            for name in ('index', 'count'):
                if name in attrs:
                    attrs[name] = int(attrs[name])
            result['binding'] = attrs
        return result
    return {}


def _target(deck, part, reference):
    directory, filename = posixpath.split(part)
    rels = parse_xml(deck.read(posixpath.join(directory, '_rels', filename + '.rels')))
    if reference is None:
        raise ValueError(f'missing chart data reference in {part}')
    rid = next((v for k, v in reference.items() if k.endswith(':id')), None)
    for rel in rels:
        if rel.get('Id') == rid and rel.get('TargetMode') != 'External':
            return posixpath.normpath(posixpath.join(directory, unquote(rel.get('Target')))).lstrip('/')
    raise ValueError(f'missing embedded data relationship in {part}')


def _chart_entries(chart, sheet, link):
    """Pair each point with its original worksheet cell by address, not ZIP order."""
    series = child(chart, 'chart', 'plotArea', 'barChart', 'ser')
    cells = {c.get('r'): c for c in sheet.iter() if tag(c) == 'c'}
    for field, axis, kind, col in [('label', 'cat', 'str', 'A'), ('value', 'val', 'num', 'B')]:
        cache = child(series, axis, kind + 'Ref', kind + 'Cache')
        if cache is None:
            raise ValueError('linked chart no longer has its original data series')
        points = {int(pt.get('idx')): child(pt, 'v') for pt in cache if tag(pt) == 'pt'}
        for i in range(link['count']):
            cell = cells.get(f'{col}{i+2}')
            value = child(cell, 'is', 't') if field == 'label' else child(cell, 'v')
            if value is None or points.get(i) is None or child(cell, 'f') is not None:
                raise ValueError('linked chart requires the original FigurePress worksheet layout')
            yield key(link, i+1, field), points[i], value


def _chart(deck, part, el, link, ident, updates, replacements):
    ref = child(el, 'graphic', 'graphicData', 'chart')
    chart_path = _target(deck, part, ref)
    chart = parse_xml(deck.read(chart_path))
    book_path = _target(deck, chart_path, child(chart, 'externalData'))
    entries = []
    with ZipFile(BytesIO(deck.read(book_path))) as book:
        sheet = parse_xml(book.read(_SHEET))
        for entry, point, cell in _chart_entries(chart, sheet, link):
            if entry in updates:
                point.text = cell.text = updates[entry]
            entries.append((entry, ident, point.text or ''))
            entries.append((entry, ident + '/xlsx', cell.text or ''))
        if replacements is not None:
            out = BytesIO()
            with ZipFile(out, 'w') as dest:
                for info in book.infolist():
                    content = ET.tostring(sheet, encoding='utf-8') if info.filename == _SHEET else book.read(info)
                    dest.writestr(info, content)
            replacements[chart_path] = ET.tostring(chart, encoding='utf-8')
            replacements[book_path] = out.getvalue()
    return entries


def _bodies(el, link):
    if link['role'] == 'table':
        table = child(el, 'graphic', 'graphicData', 'tbl')
        rows = [row for row in table if tag(row) == 'tr']
        if len(rows) != link['count'] + 1:
            raise ValueError('linked table row count changed')
        for i, row in enumerate(rows[1:], 1):
            cells = [cell for cell in row if tag(cell) == 'tc']
            if len(cells) != 2:
                raise ValueError('linked table requires two columns')
            for field, cell in zip(('label', 'value'), cells):
                yield key(link, i, field), child(cell, 'txBody')
    else:
        yield key(link), child(el, 'txBody')


def _links(shapes):
    for ident, (el, _, _) in shapes.items():
        link = metadata(el).get('binding')
        if link:
            yield ident, link


def linked_entries(deck, part, shapes):
    """Read all current copies, including the workbook and the displayed chart cache."""
    for ident, link in _links(shapes):
        el = shapes[ident][0]
        if link['role'] == 'chart':
            yield from _chart(deck, part, el, link, ident, {}, None)
        else:
            for entry, body in _bodies(el, link):
                yield entry, ident, plain_text(body)


def sync_data(deck, part, shapes, changes, replacements):
    """Stage chart parts alongside the edited slide for a single archive write."""
    links = dict(_links(shapes))
    updates = updates_for(changes, links)
    names = {entry[0] for entry in updates}
    changed = []
    for ident, link in links.items():
        if link['dataset'] not in names:
            continue
        el = shapes[ident][0]
        if link['role'] == 'chart':
            _chart(deck, part, el, link, ident, updates, replacements)
            changed.append(ident)
        else:
            for entry, body in _bodies(el, link):
                if entry in updates and plain_text(body) != updates[entry]:
                    set_text(body, {'label': updates[entry]}, {})
                    changed.append(ident)
    return changed
