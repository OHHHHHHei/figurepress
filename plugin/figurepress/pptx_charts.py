"""Inspect and synchronize native single-series column charts and embedded worksheets."""

from io import BytesIO
import posixpath
from urllib.parse import unquote
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from data_bindings import key
from pptx_export import _C, _R, _SPREADSHEET, _relationships, _workbook
from xml_text import child, parse_xml, tag


_SHEET = 'xl/worksheets/sheet1.xml'
_AXES = [('label', 'cat', 'str', 'A'), ('value', 'val', 'num', 'B')]


def _rels_path(part):
    directory, filename = posixpath.split(part)
    return posixpath.join(directory, '_rels', filename + '.rels')


def part_target(deck, part, reference):
    rels = parse_xml(deck.read(_rels_path(part)))
    if reference is None:
        raise ValueError(f'missing chart data reference in {part}')
    rid = next((v for k, v in reference.items() if k.endswith((':id', ':embed'))), None)
    for rel in rels:
        if rel.get('Id') == rid and rel.get('TargetMode') != 'External':
            target = posixpath.join(posixpath.dirname(part), unquote(rel.get('Target')))
            return posixpath.normpath(target).lstrip('/')
    raise ValueError(f'missing embedded data relationship in {part}')


def _cache(chart):
    bar = child(chart, 'chart', 'plotArea', 'barChart')
    if bar is None or sum(tag(n) == 'ser' for n in bar) != 1:
        raise ValueError('expected a single bar or column series')
    series = child(bar, 'ser')
    points = {}
    for field, axis, kind, _ in _AXES:
        ref = child(series, axis, kind + 'Ref')
        cache = child(ref, kind + 'Cache')
        if cache is None:
            raise ValueError('missing chart cache')
        rows = [pt for pt in cache if tag(pt) == 'pt']
        values = {int(pt.get('idx', '-1')): child(pt, 'v') for pt in rows}
        if len(values) != len(rows):
            raise ValueError('duplicate chart point index')
        count = child(cache, 'ptCount')
        n = int(count.get('val', '0')) if count is not None else len(values)
        if not n or len(values) != n or any(values.get(i) is None for i in range(n)):
            raise ValueError('incomplete chart points')
        points[field] = [values[i] for i in range(n)]
    if len(points['label']) != len(points['value']):
        raise ValueError('different category and value counts')
    return series, points


def _read_chart(deck, part, el):
    ref = child(el, 'graphic', 'graphicData', 'chart')
    path = part_target(deck, part, ref)
    root = parse_xml(deck.read(path))
    series, points = _cache(root)
    return path, root, series, points


def _sheet_cells(book, sheet, count):
    cells = {}
    for cell in sheet.iter():
        if tag(cell) != 'c':
            continue
        ref = cell.get('r', '')
        if ref in cells:
            raise ValueError(f'duplicate worksheet cell {ref}')
        if ref[:1] in ('A', 'B') and ref[1:].isdigit() and int(ref[1:]) > count+1 and len(cell):
            raise ValueError(f'extra worksheet data at {ref}')
        cells[ref] = cell
    strings = []
    if 'xl/sharedStrings.xml' in book.namelist():
        strings = [''.join(t.text or '' for t in si.iter() if tag(t) == 't')
                   for si in parse_xml(book.read('xl/sharedStrings.xml')) if tag(si) == 'si']
    for i in range(count):
        for field, _, _, col in _AXES:
            cell = cells.get(f'{col}{i+2}')
            if cell is None or child(cell, 'f') is not None:
                raise ValueError('expected plain worksheet data in columns A and B starting at row 2')
            value = child(cell, 'is', 't') if cell.get('t') == 'inlineStr' else child(cell, 'v')
            if value is None:
                raise ValueError('missing worksheet value')
            text = value.text or ''
            if cell.get('t') == 's':
                if not text.isdigit() or int(text) >= len(strings):
                    raise ValueError('invalid shared string reference')
                text = strings[int(text)]
            yield i, field, cell, value, text


def _write_cell(cell, value, text):
    # A shared string can belong to many unrelated cells. Localize this edit.
    if cell.get('t') == 's':
        cell.remove(value)
        cell.set('t', 'inlineStr')
        prefix = cell.tag[:-1]
        value = ET.SubElement(ET.SubElement(cell, prefix+'is'), prefix+'t')
    value.text = text


def _restore_book(deck, path, root, series, points, replacements):
    """LibreOffice can preserve chart caches while dropping the entire embedded workbook."""
    stem = posixpath.basename(path).rsplit('.', 1)[0]
    book = f'ppt/embeddings/figurepress-{stem}.xlsx'
    if book in deck.namelist() or book in replacements:
        raise ValueError('a workbook with the recovery name already exists')
    rel_path = _rels_path(path)
    rels = parse_xml(deck.read(rel_path) if rel_path in deck.namelist() else _relationships([]).encode())
    rid = 'rIdFigurePress'
    if any(rel.get('Id') == rid for rel in rels):
        raise ValueError('a workbook relationship with the recovery ID already exists')
    ET.SubElement(rels, 'Relationship', Id=rid, Type=_R+'/package',
                  Target=posixpath.relpath(book, posixpath.dirname(path)))
    replacements[rel_path] = ET.tostring(rels, encoding='utf-8')
    external = ET.Element('c:externalData', {'xmlns:c': _C, 'xmlns:r': _R, 'r:id': rid})
    at = next((i for i, n in enumerate(root) if tag(n) in ('printSettings', 'userShapes', 'extLst')), len(root))
    root.insert(at, external)
    for field, axis, kind, col in _AXES:
        formula = child(series, axis, kind+'Ref', 'f')
        if formula is None:
            raise ValueError('missing chart range')
        formula.text = f'Data!${col}$2:${col}${len(points[field])+1}'
    types = '[Content_Types].xml'
    manifest = parse_xml(replacements.get(types, deck.read(types)))
    ET.SubElement(manifest, 'Override', PartName='/'+book, ContentType=_SPREADSHEET+'sheet')
    replacements[types] = ET.tostring(manifest, encoding='utf-8')
    replacements[book] = _workbook([v.text or '' for v in points['label']], [v.text for v in points['value']])


def chart_data(deck, part, el, ident, link=None, updates=None, replacements=None, restore=False,
               *, include_style=False):
    path, chart, series, points = _read_chart(deck, part, el)
    count = len(points['value'])
    if link and count != link['count']:
        raise ValueError('linked chart row count changed')
    entries = []
    updates = updates or {}
    for field, column in points.items():
        for i, point in enumerate(column):
            if link:
                entry = key(link, i+1, field)
                if entry in updates:
                    point.text = updates[entry]
                entries.append((entry, ident, point.text or ''))
    data = {field+'s': [p.text or '' for p in column] for field, column in points.items()}
    if include_style:
        from pptx_format import paint_style, plain_text, _font_style
        plot = child(chart, 'chart', 'plotArea')
        direction = child(plot, 'barChart', 'barDir')
        if direction is None or direction.get('val') != 'col':
            raise ValueError('only column charts can be converted')
        data['text'] = plain_text(child(chart, 'chart', 'title', 'tx', 'rich'))
        data.update(paint_style(child(plot, 'catAx', 'spPr')))
        labels_style = child(plot, 'barChart', 'dLbls', 'txPr', 'p', 'pPr')
        data.update(_font_style(child(labels_style, 'defRPr')))
        data['fill'] = paint_style(child(series, 'spPr')).get('fill', '#27857E')
    external = child(chart, 'externalData')
    if external is None:
        if restore:
            _restore_book(deck, path, chart, series, points, replacements)
        elif link:
            raise ValueError('missing embedded workbook, use bind to restore from the cache')
    else:
        # Only write ranges that actually address the inspected worksheet cells.
        for field, axis, kind, col in _AXES:
            formula = child(series, axis, kind+'Ref', 'f')
            reference = (formula.text or '') if formula is not None else ''
            if reference.replace('$', '').replace("'", '') != f'Data!{col}2:{col}{count+1}':
                raise ValueError('requires a Data sheet with categories in A and values in B from row 2')
        book_path = part_target(deck, path, external)
        with ZipFile(BytesIO(deck.read(book_path))) as book:
            sheet = parse_xml(book.read(_SHEET))
            data['workbook'] = {'labels': [], 'values': []}
            for i, field, cell, value, text in _sheet_cells(book, sheet, count):
                if link:
                    entry = key(link, i+1, field)
                    if entry in updates:
                        text = updates[entry]
                        _write_cell(cell, value, text)
                    entries.append((entry, ident+'/xlsx', text))
                data['workbook'][field+'s'].append(text)
            if replacements is not None and updates:
                out = BytesIO()
                with ZipFile(out, 'w') as dest:
                    for info in book.infolist():
                        content = ET.tostring(sheet, encoding='utf-8') if info.filename == _SHEET else book.read(info)
                        dest.writestr(info, content)
                replacements[book_path] = out.getvalue()
    if replacements is not None:
        replacements[path] = ET.tostring(chart, encoding='utf-8')
    return data, entries
