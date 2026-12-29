"""Patch cells in a native diagrams.net document."""

import base64
from html import escape
import json
import math
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from urllib.parse import quote
from xml.etree import ElementTree as ET
import zlib

from document_view import drawio_view
from drawio_data import bind_parts, linked_edits
import drawio_read as drawio
from drawio_read import inspect_diagram as inspect_diagram
from reroute import changed_paths
from selection import batches
from fields import _point, _text_runs
from vector_export import _mx_label
from xml_text import INVALID_XML_CHARS, normalize_newlines, parse_xml, tag as _tag, child as _child


_ROUTE = {'sourcePoint', 'targetPoint', 'via', 'control'}
_STYLE_KEY = re.compile(r'[A-Za-z_][A-Za-z0-9_.-]*\Z')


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
    for key, attr in drawio.GEOMETRY.items():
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
    unknown = change.keys() - drawio.GEOMETRY.keys() - _ROUTE - {'id', 'label', 'runs', 'style', 'source', 'target', 'data', 'bind'}
    if unknown or len(change) == 1:
        raise ValueError(f'{ident}: supply a supported label, runs, geometry, style, terminal or route change')
    outer, cell = cells[ident]
    if 'bind' in change:
        for key, link in bind_parts(ident, cells, change['bind']):
            _set_style(cells[key][1], {'fpLink': quote(json.dumps(link, separators=(',', ':')), safe='')})
    if 'style' in change:
        _set_style(cell, change['style'])
    if 'runs' in change:
        if 'label' in change:
            raise ValueError(f'{ident}: choose label or runs')
        # draw.io's cell-wide italic bit would override upright segments.
        flag = drawio.style_map(cell.get('style', '')).get('fontStyle', '0')
        font_style = int(flag) if flag.isdigit() else 0
        runs = _text_runs(change['runs'], bool(font_style & 2))
        _set_style(cell, {'html': 1, 'fontStyle': font_style & ~2})
        owner, key = drawio.label_field(outer, cell)
        owner.set(key, _mx_label({'runs': runs}))
    elif 'label' in change:
        label = change['label']
        if not isinstance(label, str) or INVALID_XML_CHARS.search(label):
            raise ValueError(f'{ident}: label must be XML-compatible text')
        label = normalize_newlines(label)
        if drawio.style_map(cell.get('style', '')).get('html') == '1':
            label = escape(label, quote=False).replace('\n', '<br>')
        owner, key = drawio.label_field(outer, cell)
        owner.set(key, label)
    if change.keys() & {'via', 'control'} and 'fpRoute=' in cell.get('style', ''):
        _set_style(cell, {'fpRoute': None})
    if change.keys() & (drawio.GEOMETRY.keys() | _ROUTE | {'source', 'target'}):
        _set_geometry(cell, change)
    for terminal in ('source', 'target'):
        if terminal not in change:
            continue
        dest = change[terminal]
        if cell.get('edge') != '1' or not isinstance(dest, str) or dest not in cells or cells[dest][1].get('vertex') != '1':
            raise ValueError(f'{ident}: {terminal} must attach an edge to an existing vertex ID on this page')
        port = terminal + 'Port'
        if dest != cell.get(terminal) and port not in change.get('style', {}) and port in drawio.style_map(cell.get('style', '')):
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
        _, model, compressed_page, _, selected = drawio.select_page(doc, name)
        cells = drawio.cells(model)
        before = None
        geometry = drawio.GEOMETRY.keys() | _ROUTE | {'source', 'target', 'style'}
        if any(geometry & edit.keys() for edit in edits) and any(
                'fpRoute=' in cell.get('style', '') for _, cell in cells.values()):
            before = drawio_view(cells, model)
        updated = dict.fromkeys(_edit(change, cells) for change in edits)
        if any(edit.keys() & {'label', 'runs', 'data'} for edit in edits):
            linked = [drawio.describe(i, *pair) for i, pair in cells.items()
                      if any(key in pair[1].get('style', '') for key in ('fpLink=', 'fpPlotDataset='))]
            for change in linked_edits(linked, edits):
                updated[_edit(change, cells)] = None
        result = {'page': selected, 'updated': list(updated)}
        if before:
            adjusted = []
            for ident, points in changed_paths(before, drawio_view(cells, model)):
                _set_geometry(cells[ident][1], {'via': points[1:-1]})
                adjusted.append(ident)
            result['adjusted_connectors'] = adjusted
        results.append(result)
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
