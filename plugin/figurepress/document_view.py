"""Page-coordinate geometry for local previews and document quality checks."""

from pathlib import Path

from fields import _list, _number, _size, _text
from groups import Frame, bounds, union
from scene import SIDES


def _box(obj, frame, kind):
    fmt = obj['style']
    return dict(id=obj['id'], kind=kind, **frame.box(obj['geometry']), text=obj.get('label', ''),
                runs=obj.get('runs', []), align=fmt.get('align', 'center'), fontSize=float(fmt.get('fontSize', 0))*frame.sy,
                fontFamily=fmt.get('fontFamily'), bold=fmt.get('bold', False), parent=obj.get('parent'))


def _line(obj, frame):
    geo = obj['geometry']
    result = dict(id=obj['id'], kind='line', parent=obj.get('parent'))
    for terminal, key, n in [('source', 'from', '1'), ('target', 'to', '2')]:
        if terminal in obj:
            result[key] = obj[terminal]
        if terminal+'Point' in geo:
            result['x'+n], result['y'+n] = frame.point(geo[terminal+'Point'])
    if 'control' in geo:
        result['control'] = frame.point(geo['control'])
    if 'via' in geo:
        result['via'] = [frame.point(p) for p in geo['via']]
    return result


def _pptx(path, slide):
    from pptx_edit import _presentation, _read, _slide_path, _shapes, _describe, _points, group_frames
    from pptx_routes import binding

    with _presentation(path) as (deck, paths, size):
        shapes = _shapes(_read(deck, _slide_path(paths, slide)))
    if size is None:
        raise ValueError('missing slide dimensions')
    frames, items, skipped = group_frames(shapes), [], []
    for ident, (el, parent, name) in shapes.items():
        obj = _describe(ident, el, parent, name)
        geo, kind = obj['geometry'], obj['kind']
        if parent not in frames or not all(k in geo for k in 'xywh'):
            skipped.append(ident)
            continue
        frame = frames[parent]
        if kind == 'line':
            for key, point in (_points(el) or {}).items():
                geo[key+'Point'] = point
        if 'sourcePoint' in geo:
            line = _line(obj, frame)
            meta = binding(el)
            for end, key in [('source', 'from'), ('target', 'to')]:
                if meta is not None and meta.get(end+'Side') in SIDES:
                    line[key+'Side'] = meta.get(end+'Side')
            items.append(line)
        else:
            items.append(_box(obj, frame, 'freeform' if kind == 'line' else kind))
    return dict(width=int(size.get('cx'))/9525, height=int(size.get('cy'))/9525, items=items, skipped=skipped)


def _drawio(path, page):
    from drawio_edit import _read_page, _cells, _describe

    _, model, _, pages, selected = _read_page(path, page)
    cells = _cells(model)
    objects = {k: _describe(k, *v) for k, v in cells.items()}
    frames = {}

    def frame(key):
        if key not in objects:
            return Frame()
        if key not in frames:
            obj = objects[key]
            frames[key] = frame(obj['parent']).nested(obj['geometry'])
        return frames[key]

    items, skipped = {}, []
    for ident, obj in objects.items():
        if obj['class'] != 'edge':
            kind = 'group' if obj['class'] == 'group' else obj['style'].get('shape', 'rect')
            if 'text' in cells[ident][1].get('style', '').split(';'):
                kind = 'text'
            items[ident] = _box(obj, frame(obj['parent']), kind)
    for ident, obj in objects.items():
        if obj['class'] != 'edge':
            continue
        line = _line(obj, frame(obj['parent']))
        for key, n, prefix in [('from', '1', 'exit'), ('to', '2', 'entry')]:
            target = items.get(line.get(key))
            if not target:
                continue
            for axis, dim in [('x', 'w'), ('y', 'h')]:
                factor = float(obj['style'].get(prefix+axis.upper(), 0.5))
                line[axis+n] = target[axis]+factor*target[dim]
        if 'x1' in line and 'x2' in line:
            items[ident] = line
        else:
            skipped.append(ident)
    scale = float(model.get('pageScale', 1))
    return dict(width=float(model.get('pageWidth', 850))*scale, height=float(model.get('pageHeight', 1100))*scale,
                page_index=pages.index(selected), items=list(items.values()), skipped=skipped)


def document_view(source, *, slide=1, page=None):
    path = Path(source).expanduser().resolve()
    if path.suffix.lower() == '.pptx' and page is None:
        return _pptx(path, slide)
    if path.suffix.lower() == '.drawio' and slide == 1:
        return _drawio(path, page)
    if path.suffix.lower() == '.svg' and slide == 1 and page is None:
        from svg_import import scene_from_svg
        from scene import normalize
        return normalize(scene_from_svg(path))
    raise ValueError('use slide with .pptx, page with .drawio, or an unpaged .svg')


def crop_area(view, region, ids, padding):
    """Return the visible intersection in logical page units."""
    if region is not None and ids is not None:
        raise ValueError('choose either region or ids')
    if ids is not None:
        items = {item['id']: item for item in view['items']}
        keys = [_text(k, 'id') for k in _list(ids, 'ids')]
        if set(keys) - items.keys():
            raise ValueError('one or more IDs are absent or have no explicit geometry on this page')
        x, y, w, h = union(bounds(items[k]) for k in keys)
    elif region is not None:
        if not isinstance(region, list) or len(region) != 4:
            raise ValueError('region must be [x,y,width,height]')
        x, y, w, h = [_number(n, 'region') for n in region]
        _size(w, 'region width')
        _size(h, 'region height')
    else:
        return None
    pad = (12 if ids else 0) if padding is None else _number(padding, 'padding')
    if pad < 0:
        raise ValueError('padding cannot be negative')
    left, top = max(0, x-pad), max(0, y-pad)
    right, bottom = min(view['width'], x+w+pad), min(view['height'], y+h+pad)
    if left >= right or top >= bottom:
        raise ValueError('crop is empty or outside the page')
    return left, top, right, bottom
