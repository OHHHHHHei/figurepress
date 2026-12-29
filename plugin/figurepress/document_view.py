"""Page-coordinate geometry for local previews and document quality checks."""

from pathlib import Path

from fields import _list, _number, _size, _text
from groups import Frame, bounds, union
from scene import SIDES


def _box(obj, frame, kind):
    fmt = obj['style']
    return dict(id=obj['id'], kind=kind, **frame.box(obj['geometry']), text=obj.get('label', ''),
                textColor=fmt.get('textColor', fmt.get('fontColor')),
                stack=obj.get('stack'), role=obj.get('role'), fill=fmt.get('fill', fmt.get('fillColor')),
                rotation=float(obj['geometry'].get('rotation', fmt.get('rotation', 0))),
                runs=obj.get('runs', []), align=fmt.get('align', 'center'), fontSize=float(fmt.get('fontSize', 0))*frame.sy,
                fontFamily=fmt.get('fontFamily'), bold=fmt.get('bold', False), parent=obj.get('parent'))


def _line(obj, frame):
    geo = obj['geometry']
    result = dict(id=obj['id'], kind='line', parent=obj.get('parent'), role=obj.get('role'))
    # An edge label has a type size but no standalone text box to fit against.
    if obj.get('label'):
        result.update(label=obj['label'], runs=obj.get('runs', []),
                      fontSize=float(obj['style'].get('fontSize', 0))*frame.sy)
    if obj.get('route'):
        result.update(route=obj['route'], frame=frame)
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


def pptx_view(shapes, size):
    import pptx_read as pptx
    from pptx_format import table_cells
    from pptx_routes import binding
    from pptx_import import vector_drawing
    from vector_path import native_path

    if size is None:
        raise ValueError('missing slide dimensions')
    frames, items, skipped = pptx.group_frames(shapes), [], []
    for ident, (el, parent, name) in shapes.items():
        obj = pptx.describe(ident, el, parent, name)
        geo, kind = obj['geometry'], obj['kind']
        if parent not in frames or not all(k in geo for k in 'xywh'):
            skipped.append(ident)
            continue
        frame = frames[parent]
        if kind == 'line':
            for key, point in (pptx.points(el) or {}).items():
                geo[key+'Point'] = point
        if 'sourcePoint' in geo:
            line = _line(obj, frame)
            meta = binding(el)
            if meta is not None and meta.get('bus'):
                line['bus'] = meta.get('bus')
            for end, key in [('source', 'from'), ('target', 'to')]:
                if meta is not None and meta.get(end+'Side') in SIDES:
                    line[key+'Side'] = meta.get(end+'Side')
                    if meta.get(end+'Offset'):
                        line[key+'Offset'] = float(meta.get(end+'Offset'))
            items.append(line)
        else:
            box = _box(obj, frame, 'freeform' if kind == 'line' else kind)
            if kind == 'table':
                box['cells'] = list(table_cells(pptx.get_table(el), frame))
            elif kind == 'freeform' and box['fill'] not in (None, 'none'):
                try:
                    box['outline'] = native_path(vector_drawing(el, box), obj['style'])
                except (ValueError, KeyError):
                    box['outline'] = None
            items.append(box)
    return dict(width=int(size.get('cx'))/9525, height=int(size.get('cy'))/9525, items=items, skipped=skipped)


def drawio_view(cells, model, *, include_data=False):
    import drawio_read as drawio
    from drawio_data import audit_data
    from drawio_import import read_stencil

    objects = {k: drawio.describe(k, *v) for k, v in cells.items()}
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
            box = _box(obj, frame(obj['parent']), kind)
            if kind == 'stencil':
                try:
                    box['outline'] = read_stencil(dict(obj, geometry=box), cells[ident][1])
                    # Generated interval polygons live in the plot's group alongside its traces.
                    if obj.get('scene_kind') == 'polyline' and not box['text']:
                        owner, _, index = obj.get('scene_id', '').rpartition('-band-')
                        if index.isdigit() and owner == objects.get(obj['parent'], {}).get('scene_id'):
                            box['plot_band'] = owner
                except (ValueError, KeyError, IndexError):
                    box['outline'] = None
            items[ident] = box
    for ident, obj in objects.items():
        if obj['class'] != 'edge':
            continue
        line = _line(obj, frame(obj['parent']))
        if obj.get('bus'):
            line['bus'] = obj['bus']
        for key, n, prefix in [('from', '1', 'exit'), ('to', '2', 'entry')]:
            target = items.get(line.get(key))
            if not target:
                continue
            port = tuple(float(obj['style'].get(prefix+axis, 0.5)) for axis in 'XY')
            if obj['style'].get('fp'+key+'Side') in SIDES:
                line[key+'Side'] = obj['style']['fp'+key+'Side']
                line[key+'Offset'] = float(obj['style']['fp'+key+'Offset'])
            elif port in SIDES.values():
                line[key+'Side'] = next(side for side, xy in SIDES.items() if xy == port)
            for axis, dim, factor in zip('xy', 'wh', port):
                line[axis+n] = target[axis]+factor*target[dim]
        if 'x1' in line and 'x2' in line:
            items[ident] = line
        else:
            skipped.append(ident)
    scale = float(model.get('pageScale', 1))
    return dict(background=model.get('background', '#FFFFFF'), width=float(model.get('pageWidth', 850))*scale, height=float(model.get('pageHeight', 1100))*scale,
                **(audit_data(objects) if include_data else {}),
                items=list(items.values()), skipped=skipped)


def read_slide(path, slide, *, include_data=False):
    import pptx_read as pptx
    from pptx_data import audit_data
    with pptx.presentation(path) as (deck, paths, size):
        part = pptx.slide_path(paths, slide)
        from pptx_format import paint_style
        from xml_text import child
        root = pptx.read_part(deck, part)
        shapes = pptx.index_shapes(root)
        view = pptx_view(shapes, size)
        view['background'] = paint_style(child(root, 'cSld', 'bg', 'bgPr')).get('fill')
        if include_data:
            view.update(audit_data(deck, part, shapes))
        return view


def read_page(path, page, *, include_data=False):
    import drawio_read as drawio
    _, model, _, pages, selected = drawio.read_page(path, page)
    view = drawio_view(drawio.cells(model), model, include_data=include_data)
    view['page_index'] = pages.index(selected)
    return view


def document_view(source, *, slide=1, page=None, include_data=False):
    path = Path(source).expanduser().resolve()
    if path.suffix.lower() == '.pptx' and page is None:
        return read_slide(path, slide, include_data=include_data)
    if path.suffix.lower() == '.drawio' and slide == 1:
        return read_page(path, page, include_data=include_data)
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
