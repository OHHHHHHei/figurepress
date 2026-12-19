"""Inspect and patch existing PowerPoint slides, keeping the rest of the package intact."""

from contextlib import contextmanager
from copy import copy
from pathlib import Path
import posixpath
from tempfile import TemporaryDirectory
from urllib.parse import unquote
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile

from selection import batches, select
from groups import Frame
from fields import _fields, _list, _number
from pptx_routes import binding, infer_bindings, move_path, read_path
from pptx_export import _A, _P, _emu
from pptx_format import PAINT, TEXT, checked_style, ensure, paint_style, read_text, set_paint, set_text
from xml_text import child, parse_xml, tag


_GEOMETRY = {'x': ('off', 'x'), 'y': ('off', 'y'), 'w': ('ext', 'cx'), 'h': ('ext', 'cy')}
_ENDS = {'source': 'stCxn', 'target': 'endCxn'}
_LABEL = {'label', 'runs'}
_KINDS = {'sp': 'shape', 'cxnSp': 'line', 'grpSp': 'group', 'pic': 'image', 'graphicFrame': 'frame'}


def _read(deck, path):
    try:
        return parse_xml(deck.read(path))
    except KeyError as exc:
        raise ValueError(f'missing PowerPoint part {path}') from exc


@contextmanager
def _presentation(source):
    # The presentation relationships determine slide order, including after a manual reorder.
    if source.suffix.lower() != '.pptx':
        raise ValueError('source must be a .pptx file')
    try:
        with ZipFile(source) as deck:
            pres = _read(deck, 'ppt/presentation.xml')
            rels = _read(deck, 'ppt/_rels/presentation.xml.rels')
            paths = {rel.get('Id'): posixpath.normpath(posixpath.join('ppt', unquote(rel.get('Target', '')))).lstrip('/')
                     for rel in rels if rel.get('Type', '').endswith('/slide')}
            slide_ids = child(pres, 'sldIdLst')
            if slide_ids is None:
                raise ValueError('presentation has no slides')
            slides = []
            for el in slide_ids:
                if tag(el) == 'sldId':
                    key = next((v for k, v in el.items() if k.endswith(':id')), None)
                    if key not in paths:
                        raise ValueError('missing slide relationship')
                    slides.append(paths[key])
            yield deck, slides, child(pres, 'sldSz')
    except BadZipFile as exc:
        raise ValueError('expected an unencrypted PPTX archive') from exc


def _slide_path(slides, number):
    if type(number) is not int or not 1 <= number <= len(slides):
        raise ValueError(f'slide must be between 1 and {len(slides)}')
    return slides[number-1]


def _shapes(slide):
    shapes = {}

    def walk(tree, parent=None):
        for el in tree:
            if tag(el) not in _KINDS:
                continue
            nv = next((n for n in el if tag(n).startswith('nv')), None)
            info = child(nv, 'cNvPr')
            ident = info.get('id') if info is not None else None
            if not ident or ident in shapes:
                raise ValueError('expected unique PowerPoint shape IDs within the slide')
            shapes[ident] = (el, parent, info.get('name', ''))
            if tag(el) == 'grpSp':
                walk(el, ident)

    tree = child(slide, 'cSld', 'spTree')
    if tree is None:
        raise ValueError('missing slide shape tree')
    walk(tree)
    return shapes


def _transform(el):
    if tag(el) == 'graphicFrame':
        return child(el, 'xfrm')
    return child(el, 'grpSpPr' if tag(el) == 'grpSp' else 'spPr', 'xfrm')


def _geometry(el):
    tr = _transform(el)
    result = {}
    if tr is not None:
        for key, (name, attr) in _GEOMETRY.items():
            prop = child(tr, name)
            if prop is not None and attr in prop.attrib:
                result[key] = int(prop.get(attr)) / 9525
        if 'rot' in tr.attrib:
            result['rotation'] = int(tr.get('rot')) / 60000
        for flag in ('flipH', 'flipV'):
            if tr.get(flag) in ('1', 'true'):
                result[flag] = True
    return result


def group_frames(shapes, before=None):
    """Map local coordinates through unrotated nested groups, optionally before a batch edit."""
    frames = {None: Frame()}
    for key, (el, parent, _) in shapes.items():
        if tag(el) != 'grpSp' or parent not in frames:
            continue
        geo = before[key] if before and key in before else _geometry(el)
        if not _GEOMETRY.keys() <= geo.keys():
            continue
        tr = _transform(el)
        off, ext = child(tr, 'chOff'), child(tr, 'chExt')
        origin = (int(off.get('x'))/9525, int(off.get('y'))/9525) if off is not None else (0, 0)
        span = (int(ext.get('cx'))/9525, int(ext.get('cy'))/9525) if ext is not None else (0, 0)
        frames[key] = frames[parent].nested(geo, origin, span)
    return frames


def _table(el):
    return child(el, 'graphic', 'graphicData', 'tbl')


def _rows(table):
    return [[tc for tc in row if tag(tc) == 'tc'] for row in table if tag(row) == 'tr']


def _kind(el):
    if tag(el) == 'graphicFrame':
        if _table(el) is not None:
            return 'table'
        if child(el, 'graphic', 'graphicData', 'chart') is not None:
            return 'chart'
    if tag(el) == 'sp':
        nv = child(el, 'nvSpPr', 'cNvSpPr')
        if nv is not None and nv.get('txBox') in ('1', 'true'):
            return 'text'
        if child(el, 'spPr', 'custGeom') is not None:
            return 'freeform'
        preset = child(el, 'spPr', 'prstGeom')
        if preset is not None:
            return preset.get('prst', 'shape')
    return _KINDS[tag(el)]


def _describe(ident, el, parent, name):
    style = paint_style(child(el, 'spPr'))
    result = dict(id=ident, name=name, parent=parent, kind=_kind(el), geometry=_geometry(el), style=style)
    body = child(el, 'txBody')
    if body is not None:
        text, font = read_text(body)
        result.update(text)
        style.update(font)
    table = _table(el)
    if table is not None:
        result['rows'] = [[read_text(child(tc, 'txBody'))[0]['label'] for tc in row] for row in _rows(table)]
    if result['kind'] == 'freeform':
        route = read_path(el, result['geometry'])
        if route:
            result['geometry'].update(route)
            links = binding(el)
            if links is not None:
                result.update({k: links.get(k) for k in ('source', 'target') if links.get(k)})
    for end, name in _ENDS.items():
        ref = child(el, 'nvCxnSpPr', 'cNvCxnSpPr', name)
        if ref is not None:
            result[end] = ref.get('id')
            result[end+'Site'] = int(ref.get('idx', '0'))
    return result


def inspect_pptx(source, slide=1, ids=None, *, query=None, fields=None, compact=False):
    source = Path(source).expanduser().resolve()
    with _presentation(source) as (deck, paths, size):
        shapes = _shapes(_read(deck, _slide_path(paths, slide)))
        selected = select(shapes, _describe, 'shapes', ids=ids, query=query, fields=fields, compact=compact)
        result = dict(source=str(source), slide=slide, slide_count=len(paths), **selected)
        if size is not None:
            result.update(width=int(size.get('cx')) / 9525, height=int(size.get('cy')) / 9525)
        return result


def _set_geometry(el, change):
    tr = _transform(el)
    if tr is None:
        if tag(el) != 'sp' or not _GEOMETRY.keys() <= change.keys():
            raise ValueError('inherited position needs explicit x, y, w and h')
        tr = ET.Element('a:xfrm')
        child(el, 'spPr').insert(0, tr)
        ET.SubElement(tr, 'a:off')
        ET.SubElement(tr, 'a:ext')
    for key, (name, attr) in _GEOMETRY.items():
        if key not in change:
            continue
        value = _emu(_number(change[key], key))
        prop = child(tr, name)
        if prop is None or (name == 'ext' and value < 0):
            raise ValueError(f'cannot set {key} on this shape')
        if name == 'ext' and _table(el) is not None:
            table = _table(el)
            parts = ([n for n in child(table, 'tblGrid') if tag(n) == 'gridCol'] if key == 'w'
                     else [n for n in table if tag(n) == 'tr'])
            total = sum(int(n.get(key, '0')) for n in parts)
            if total <= 0:
                raise ValueError('missing table dimensions')
            for part in parts:
                part.set(key, str(round(int(part.get(key, '0')) * value / total)))
        prop.set(attr, str(value))


def _cell_text(cell):
    body = child(cell, 'txBody')
    if body is None:
        body = ensure(cell, 'txBody', {'tcPr', 'extLst'})
        ET.SubElement(body, 'a:bodyPr')
        ET.SubElement(body, 'a:p')
    return body


def _edit_table(table, change, style):
    rows = _rows(table)
    if style:
        for row in rows:
            for cell in row:
                set_text(_cell_text(cell), {}, style)
    if 'cells' not in change:
        return
    for edit in _list(change['cells'], 'cells'):
        _fields(edit, {'row', 'column', 'style'} | _LABEL, 'cell')
        r, c = edit.get('row'), edit.get('column')
        if type(r) is not int or type(c) is not int or not (1 <= r <= len(rows) and 1 <= c <= len(rows[r-1])):
            raise ValueError('cell row and column must be 1-based indices within the table')
        cell = rows[r-1][c-1]
        if cell.get('hMerge') in ('1', 'true') or cell.get('vMerge') in ('1', 'true'):
            raise ValueError('edit the top-left cell of a merged range')
        fmt = checked_style(edit.get('style', {}), TEXT | {'fill'})
        if 'fill' in fmt:
            set_paint(ensure(cell, 'tcPr', {'extLst'}), fmt)
        if edit.keys() & _LABEL or fmt.keys() & TEXT:
            set_text(_cell_text(cell), edit, fmt)


def _edit_shape(el, change):
    if change.keys() & _GEOMETRY.keys():
        _set_geometry(el, change)
    table = _table(el)
    allowed = {'sp': PAINT | TEXT, 'cxnSp': PAINT - {'fill'}, 'pic': {'stroke', 'strokeWidth', 'dashed'}}
    style = checked_style(change.get('style', {}), allowed.get(tag(el), TEXT if table is not None else set()))
    if 'cells' in change and table is None:
        raise ValueError('cells requires a table')
    if change.keys() & _LABEL and tag(el) != 'sp':
        raise ValueError('label or runs requires a text box or shape')
    if table is not None:
        _edit_table(table, change, style)
    if style.keys() & PAINT:
        set_paint(child(el, 'spPr'), style)
    if tag(el) == 'sp' and (change.keys() & _LABEL or style.keys() & TEXT):
        body = child(el, 'txBody')
        if body is None:
            body = ET.Element('p:txBody')
            ext = child(el, 'extLst')
            el.insert(list(el).index(ext) if ext is not None else len(el), body)
            ET.SubElement(body, 'a:bodyPr')
            ET.SubElement(body, 'a:lstStyle')
            ET.SubElement(body, 'a:p')
        set_text(body, change, style)


def _points(line):
    box = _geometry(line)
    preset = child(line, 'spPr', 'prstGeom')
    if (preset is None or preset.get('prst') not in ('line', 'straightConnector1')
            or not _GEOMETRY.keys() <= box.keys() or box.get('rotation')):
        return None
    x, y, w, h = (box[k] for k in _GEOMETRY)
    a, b = (x+w, x) if box.get('flipH') else (x, x+w)
    c, d = (y+h, y) if box.get('flipV') else (y, y+h)
    return {'source': (a, c), 'target': (b, d)}


def _set_points(line, points):
    (x, y), (u, v) = points['source'], points['target']
    _set_geometry(line, dict(x=min(x, u), y=min(y, v), w=abs(x-u), h=abs(y-v)))
    tr = _transform(line)
    for flag, flip in [('flipH', u < x), ('flipV', v < y)]:
        if flip:
            tr.set(flag, '1')
        else:
            tr.attrib.pop(flag, None)


def _reconnect(el, parent, shapes, change):
    points = _points(el) if tag(el) == 'cxnSp' else None
    if not points:
        raise ValueError('changing terminals requires a straight PowerPoint connector')
    props = child(el, 'nvCxnSpPr', 'cNvCxnSpPr')
    for end, name in _ENDS.items():
        if end not in change:
            continue
        ident = change[end]
        if ident is None:
            ref = child(props, name)
            if ref is not None:
                props.remove(ref)
            continue
        if not isinstance(ident, str) or ident not in shapes:
            raise ValueError(f'{end} must identify a shape on this slide')
        target, group, _ = shapes[ident]
        box = _geometry(target)
        kind = _kind(target)
        if (parent != group or kind not in ('rect', 'roundRect', 'ellipse', 'diamond', 'text', 'image')
                or box.get('rotation') or box.get('flipH') or box.get('flipV') or not _GEOMETRY.keys() <= box.keys()):
            raise ValueError('connect to an unrotated basic shape within the same group')
        x, y, w, h = (box[k] for k in _GEOMETRY)
        ports = [(x+w/2, y), (x, y+h/2), (x+w/2, y+h), (x+w, y+h/2)]
        u, v = points['target' if end == 'source' else 'source']
        idx = min(range(4), key=lambda i: (ports[i][0]-u)**2 + (ports[i][1]-v)**2)
        points[end] = ports[idx]
        ref = ensure(props, name, {'endCxn', 'extLst'} if end == 'source' else {'extLst'})
        ref.set('id', ident)
        ref.set('idx', str(idx * (2 if kind == 'ellipse' else 1)))
    _set_points(el, points)


def _follow(shapes, moved, reconnected):
    """Keep the cached endpoints in sync for viewers that don't reroute straight lines."""
    adjusted = []
    previous_frames, frames = group_frames(shapes, moved), group_frames(shapes)
    for ident, (el, parent, _) in shapes.items():
        links = binding(el)
        if links is not None:
            path = read_path(el, _geometry(el))
            if not path:
                continue
            points = {end: tuple(path[end+'Point']) for end in _ENDS}
        elif tag(el) == 'cxnSp':
            points = _points(el)
        else:
            continue
        if not points:
            continue
        before = points.copy()
        for end, name in _ENDS.items():
            ref = child(el, 'nvCxnSpPr', 'cNvCxnSpPr', name)
            key = links.get(end) if links is not None else (ref.get('id') if ref is not None else None)
            if key not in shapes or (ident, end) in reconnected:
                continue
            target, group, _ = shapes[key]
            if key not in moved and previous_frames.get(group) == frames.get(group):
                continue
            new = _geometry(target)
            old = moved.get(key, new)
            if not _GEOMETRY.keys() <= old.keys():
                continue
            if parent != group:
                # A slide-level path can attach to a child of a moved or resized native group.
                if parent is not None or group not in previous_frames or group not in frames:
                    continue
                old, new = previous_frames[group].box(old), frames[group].box(new)
            # Preserve the relative position of the existing site, even on custom shapes.
            points[end] = tuple(new[pos] + (p-old[pos]) * (new[size]/old[size] if old[size] else 1)
                                for p, pos, size in zip(points[end], 'xy', 'wh'))
        if points != before:
            if links is not None:
                move_path(el, path, points)
            else:
                _set_points(el, points)
            adjusted.append(ident)
    return adjusted


def _patch(slide, changes, infer_routes=False):
    shapes = _shapes(slide)
    if infer_routes:
        infer_bindings(shapes, {key: _geometry(obj[0]) for key, obj in shapes.items()})
    updated, moved, reconnected = {}, {}, set()
    allowed = _GEOMETRY.keys() | _LABEL | _ENDS.keys() | {'id', 'style', 'cells'}
    for change in changes:
        _fields(change, allowed, 'change')
        ident = change.get('id')
        if not isinstance(ident, str) or ident not in shapes or len(change) < 2:
            raise ValueError(f'supply an existing shape id and edits, received {ident!r}')
        el, parent, _ = shapes[ident]
        if change.keys() & _GEOMETRY.keys() and ident not in moved:
            moved[ident] = _geometry(el)
        try:
            _edit_shape(el, change)
        except ValueError as error:
            raise ValueError(f'shape {ident}: {error}') from error
        updated[ident] = None
    # Resolve new connections against the final positions, independent of batch order.
    for change in changes:
        if change.keys() & _ENDS.keys():
            ident = change['id']
            el, parent, _ = shapes[ident]
            _reconnect(el, parent, shapes, change)
            reconnected.update((ident, end) for end in _ENDS if end in change)
    adjusted = _follow(shapes, moved, reconnected) if moved else []
    for prefix, uri in (('a', _A), ('p', _P)):
        slide.attrib.setdefault('xmlns:' + prefix, uri)
    return list(updated), adjusted


def edit_pptx(source, output, changes, slide=1, *, infer_routes=False):
    """Patch selected slides in one pass, then replace the destination only after the ZIP is complete."""
    source = Path(source).expanduser().resolve()
    output = Path(output).expanduser().resolve()
    if output.suffix.lower() != '.pptx':
        raise ValueError('output must be a .pptx path')
    if type(infer_routes) is not bool:
        raise ValueError('infer_routes must be a boolean')
    grouped = batches(changes, 'slide', slide)
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent, prefix='.figurepress-') as folder:
        tmp = Path(folder) / 'edited.pptx'
        with _presentation(source) as (deck, paths, _):
            replacements, results = {}, []
            for number, edits in grouped.items():
                part = _slide_path(paths, number)
                root = _read(deck, part)
                updated, adjusted = _patch(root, edits, infer_routes)
                results.append(dict(slide=number, updated=updated, adjusted_connectors=adjusted))
                replacements[part] = ET.tostring(root, encoding='utf-8', xml_declaration=True)
            with ZipFile(tmp, 'w') as dest:
                dest.comment = deck.comment
                for entry in deck.infolist():
                    data = replacements.get(entry.filename)
                    dest.writestr(copy(entry), data if data is not None else deck.read(entry))
        if output.exists():
            tmp.chmod(output.stat().st_mode)
        tmp.replace(output)
    return dict(output=str(output), **(results[0] if len(results) == 1 else {'slides': results}))
