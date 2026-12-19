"""Patch selected PowerPoint slides while retaining the rest of the package."""

from copy import copy
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from document_view import pptx_view
from fields import _fields, _list, _number
from pptx_data import bind, sync_data
from pptx_export import _A, _P, _emu
from pptx_format import PAINT, TEXT, checked_style, ensure, set_paint, set_text
import pptx_read as pptx
from pptx_read import inspect_pptx as inspect_pptx
from pptx_routes import binding, infer_bindings, move_path, read_path, set_path
from reroute import changed_paths
from selection import batches
from xml_text import child, tag


_LABEL = {'label', 'runs'}


def _set_geometry(el, change):
    tr = pptx.transform(el)
    if tr is None:
        if tag(el) != 'sp' or not pptx.GEOMETRY.keys() <= change.keys():
            raise ValueError('inherited position needs explicit x, y, w and h')
        tr = ET.Element('a:xfrm')
        child(el, 'spPr').insert(0, tr)
        ET.SubElement(tr, 'a:off')
        ET.SubElement(tr, 'a:ext')
    for key, (name, attr) in pptx.GEOMETRY.items():
        if key not in change:
            continue
        value = _emu(_number(change[key], key))
        prop = child(tr, name)
        if prop is None or (name == 'ext' and value < 0):
            raise ValueError(f'cannot set {key} on this shape')
        if name == 'ext' and pptx.get_table(el) is not None:
            table = pptx.get_table(el)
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
    rows = pptx.rows(table)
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
    if change.keys() & pptx.GEOMETRY.keys():
        _set_geometry(el, change)
    table = pptx.get_table(el)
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


def _set_points(line, points):
    (x, y), (u, v) = points['source'], points['target']
    _set_geometry(line, dict(x=min(x, u), y=min(y, v), w=abs(x-u), h=abs(y-v)))
    tr = pptx.transform(line)
    for flag, flip in [('flipH', u < x), ('flipV', v < y)]:
        if flip:
            tr.set(flag, '1')
        else:
            tr.attrib.pop(flag, None)


def _reconnect(el, parent, shapes, change):
    points = pptx.points(el) if tag(el) == 'cxnSp' else None
    if not points:
        raise ValueError('changing terminals requires a straight PowerPoint connector')
    props = child(el, 'nvCxnSpPr', 'cNvCxnSpPr')
    for end, name in pptx.ENDS.items():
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
        box = pptx.geometry(target)
        kind = pptx.kind(target)
        if (parent != group or kind not in ('rect', 'roundRect', 'ellipse', 'diamond', 'text', 'image')
                or box.get('rotation') or box.get('flipH') or box.get('flipV') or not pptx.GEOMETRY.keys() <= box.keys()):
            raise ValueError('connect to an unrotated basic shape within the same group')
        x, y, w, h = (box[k] for k in pptx.GEOMETRY)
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
    previous_frames, frames = pptx.group_frames(shapes, moved), pptx.group_frames(shapes)
    for ident, (el, parent, _) in shapes.items():
        links = binding(el)
        if links is not None:
            if links.get('auto'):
                continue  # Routed once against final geometry after the batch.
            path = read_path(el, pptx.geometry(el))
            if not path:
                continue
            points = {end: tuple(path[end+'Point']) for end in pptx.ENDS}
        elif tag(el) == 'cxnSp':
            points = pptx.points(el)
        else:
            continue
        if not points:
            continue
        before = points.copy()
        for end, name in pptx.ENDS.items():
            ref = child(el, 'nvCxnSpPr', 'cNvCxnSpPr', name)
            key = links.get(end) if links is not None else (ref.get('id') if ref is not None else None)
            if key not in shapes or (ident, end) in reconnected:
                continue
            target, group, _ = shapes[key]
            if key not in moved and previous_frames.get(group) == frames.get(group):
                continue
            new = pptx.geometry(target)
            old = moved.get(key, new)
            if not pptx.GEOMETRY.keys() <= old.keys():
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


def _patch(slide, shapes, size, changes, infer_routes=False):
    before = None
    if any(pptx.GEOMETRY.keys() & change.keys() for change in changes):
        if any(link is not None and link.get('auto') for link in (binding(el) for el, _, _ in shapes.values())):
            before = pptx_view(shapes, size)
    if infer_routes:
        infer_bindings(shapes, {key: pptx.geometry(obj[0]) for key, obj in shapes.items()})
    updated, moved, reconnected = {}, {}, set()
    allowed = pptx.GEOMETRY.keys() | _LABEL | pptx.ENDS.keys() | {'id', 'style', 'cells', 'data', 'bind'}
    for change in changes:
        _fields(change, allowed, 'change')
        ident = change.get('id')
        if not isinstance(ident, str) or ident not in shapes or len(change) < 2:
            raise ValueError(f'supply an existing shape id and edits, received {ident!r}')
        el, parent, _ = shapes[ident]
        if change.keys() & pptx.GEOMETRY.keys() and ident not in moved:
            moved[ident] = pptx.geometry(el)
        try:
            if 'bind' in change:
                bind(el, change['bind'])
            _edit_shape(el, change)
        except ValueError as error:
            raise ValueError(f'shape {ident}: {error}') from error
        updated[ident] = None
    # Resolve new connections against the final positions, independent of batch order.
    for change in changes:
        if change.keys() & pptx.ENDS.keys():
            ident = change['id']
            el, parent, _ = shapes[ident]
            _reconnect(el, parent, shapes, change)
            reconnected.update((ident, end) for end in pptx.ENDS if end in change)
    adjusted = _follow(shapes, moved, reconnected) if moved else []
    if before:
        for ident, path in changed_paths(before, pptx_view(shapes, size)):
            set_path(shapes[ident][0], path, rebuild=True)
            adjusted.append(ident)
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
        with pptx.presentation(source) as (deck, paths, size):
            replacements, results = {}, []
            for number, edits in grouped.items():
                part = pptx.slide_path(paths, number)
                root = pptx.read_part(deck, part)
                shapes = pptx.index_shapes(root)
                updated, adjusted = _patch(root, shapes, size, edits, infer_routes)
                if any(edit.keys() & {'label', 'runs', 'cells', 'data', 'bind'} for edit in edits):
                    synced = sync_data(deck, part, shapes, edits, replacements)
                    updated = list(dict.fromkeys(updated + synced))
                results.append(dict(slide=number, updated=updated, adjusted_connectors=adjusted))
                replacements[part] = ET.tostring(root, encoding='utf-8', xml_declaration=True)
            with ZipFile(tmp, 'w') as dest:
                dest.comment = deck.comment
                for entry in deck.infolist():
                    data = replacements.get(entry.filename)
                    dest.writestr(copy(entry), data if data is not None else deck.read(entry))
                for name in replacements.keys() - set(deck.namelist()):
                    dest.writestr(name, replacements[name])
        if output.exists():
            tmp.chmod(output.stat().st_mode)
        tmp.replace(output)
    return dict(output=str(output), **(results[0] if len(results) == 1 else {'slides': results}))
