"""Read editable mxGraph shapes, terminals and FigurePress data groups."""

from base64 import b64decode
from collections import defaultdict
import math
import re
from urllib.parse import unquote
import zlib

import drawio_read as drawio
import vector_path
from drawio_data import audit_data
from native_scene import NativePage, line_fields
from scene import SIDES, rotate_point
from xml_text import child, parse_xml, tag


def _style(obj):
    style = obj['style']
    result = {}
    for native, key in [('fillColor', 'fill'), ('strokeColor', 'stroke'), ('fontColor', 'textColor'),
                        ('align', 'align'), ('fontFamily', 'fontFamily'),
                        ('imageBackground', 'fill'), ('imageBorder', 'stroke')]:
        if native in style:
            result[key] = style[native]
    for key in ('strokeWidth', 'fontSize'):
        if key in style:
            result[key] = float(style[key])
    if 'fontStyle' in style:
        flags = int(style['fontStyle'])
        result.update(bold=bool(flags & 1), italic=bool(flags & 2))
    if 'dashed' in style:
        result['dashed'] = style['dashed'] == '1'
    if 'endArrow' in style:
        result['arrow'] = style['endArrow'] != 'none'
    return result


def _reverse_edge(fields):
    """Normalize a start-only arrow to a target arrow, retaining the same path."""
    for left, right in (('from', 'to'), ('fromSide', 'toSide'), ('fromOffset', 'toOffset'),
                        ('x1', 'x2'), ('y1', 'y2')):
        start, end = fields.pop(left, None), fields.pop(right, None)
        if start is not None:
            fields[right] = start
        if end is not None:
            fields[left] = end
    for path in ('via', 'points'):
        if path in fields:
            fields[path] = fields[path][::-1]
    fields['arrow'] = True


def _port(style, port, terminal):
    """Map an mxGraph constraint to the same point on a scene perimeter."""
    x, y = float(style[port+'X']), float(style[port+'Y'])
    for side, xy in SIDES.items():
        if (x, y) == xy:
            return side, None
    shape = terminal.get('style', {}).get('shape', 'rectangle')
    dx, dy = x - .5, y - .5
    if shape == 'ellipse':
        # mxGraph projects the ray through the constraint onto the ellipse.
        radius = math.hypot(dx, dy)
        if radius and (style.get(port+'Perimeter') != '0' or math.isclose(radius, .5)):
            if abs(dx) > abs(dy):
                return ('right' if dx > 0 else 'left'), .5 + dy / (2 * radius)
            return ('bottom' if dy > 0 else 'top'), .5 + dx / (2 * radius)
    elif shape in ('rectangle', 'roundRect', 'group'):
        if x in (0, 1) and 0 < y < 1:
            return ('right' if x else 'left'), y
        if y in (0, 1) and 0 < x < 1:
            return ('bottom' if y else 'top'), x
    raise ValueError(f'unsupported {port} port {(x, y)}')


def _edge(obj, objects):
    style = obj['style']
    if obj['label']:
        raise ValueError('edge labels are unsupported')
    start_arrow = style.get('startArrow', 'none') != 'none'
    end_arrow = style.get('endArrow', 'none') != 'none'
    if start_arrow and end_arrow:
        raise ValueError('edges with arrows at both ends are unsupported')
    fields = line_fields(obj, obj['geometry'])
    for key, port in [('from', 'exit'), ('to', 'entry')]:
        if key not in fields:
            continue
        if any(float(style.get(port + axis, 0)) for axis in ('Dx', 'Dy')):
            raise ValueError(f'unsupported pixel offset at {port} port')
        if 'fp'+key+'Side' in style:
            fields[key+'Side'] = style['fp'+key+'Side']
            fields[key+'Offset'] = float(style['fp'+key+'Offset'])
        elif port+'X' in style and port+'Y' in style:
            side, offset = _port(style, port, objects.get(fields[key], {}))
            fields[key+'Side'] = side
            if offset is not None:
                fields[key+'Offset'] = offset
    if start_arrow:
        _reverse_edge(fields)
    return {**_style(obj), **fields}


def read_stencil(obj, cell):
    style = obj['style']
    if float(style.get('rotation', 0)) or any(style.get(k) == '1' for k in ('flipH', 'flipV')):
        raise ValueError('rotated or mirrored custom stencil')
    shape = drawio.style_map(cell.get('style', ''))['shape']
    try:
        raw = zlib.decompress(b64decode(shape[8:-1]), -15)
    except zlib.error as exc:
        raise ValueError('invalid stencil') from exc
    stencil = parse_xml(unquote(raw.decode()).encode())
    path = child(stencil, 'foreground', 'path')
    geo = obj['geometry']
    if any(float(stencil.get(k, '0')) <= 0 for k in ('w', 'h')):
        raise ValueError('invalid stencil dimensions')
    if stencil.get('name') == 'Path' and path is not None:
        names = {name: code for code, name in vector_path.STENCIL.items()}
        ops = []
        for step in path:
            code = names[tag(step)]
            count = vector_path.ARITY[code]
            points = []
            for index in range(count):
                suffix = str(index+1) if count > 1 else ''
                points.append([geo[a] + float(step.attrib[a+suffix])*geo[size]/float(stencil.attrib[size])
                               for a, size in [('x', 'w'), ('y', 'h')]])
            ops.append((code, points))
        return vector_path.native_path(vector_path.serialize(ops), _style(obj))
    if stencil.get('name') != 'Polygon' or path is None or tag(path[-1]) != 'close':
        raise ValueError('unsupported custom stencil')
    points = [[geo[a] + float(p.get(a))*geo[size]/float(stencil.get(size))
               for a, size in [('x', 'w'), ('y', 'h')]] for p in path[:-1]]
    return dict(kind='polyline', points=points, closed=True, **_style(obj))


def _item(obj, cell, objects):
    style, geo = obj['style'], obj['geometry']
    if obj['class'] == 'edge':
        return _edge(obj, objects)
    if obj['class'] == 'group':
        item = dict(kind='group', x=geo['x'], y=geo['y'], native=True, items=[])
        if float(style.get('rotation', 0)):
            item['rotation'] = float(style['rotation']) % 360
        return item
    if geo.get('relative'):
        raise ValueError('relative vertex geometry')
    shape = style.get('shape', 'rectangle')
    if shape == 'stencil':
        return read_stencil(obj, cell)
    if shape == 'trapezoid' and not obj['label']:
        if any(style.get(k) == '1' for k in ('flipH', 'flipV', 'fixedSize')) or style.get('direction', 'east') != 'east':
            raise ValueError('unsupported trapezoid orientation or fixed size')
        x, y, w, h = (geo[k] for k in ('x', 'y', 'w', 'h'))
        inset = w * min(.5, max(0, float(style.get('size', .2))))
        corners = [(x+inset, y), (x+w-inset, y), (x+w, y+h), (x, y+h)]
        angle = float(style.get('rotation', 0))
        points = [list(rotate_point(a, b, angle, x+w/2, y+h/2)) for a, b in corners]
        return dict(kind='polyline', points=points, closed=True, **_style(obj))
    result = {**geo, **_style(obj)}
    if float(style.get('rotation', 0)):
        result['rotation'] = float(style['rotation']) % 360
    tokens = cell.get('style', '').split(';')
    if shape == 'image':
        uri = drawio.style_map(cell.get('style', ''))['image']
        if not uri.startswith(('data:image/png,', 'data:image/jpeg,')):
            raise ValueError('expected an embedded PNG or JPEG')
        return dict(result, kind='image', src=uri.replace(',', ';base64,', 1))
    if 'text' in tokens:
        shape = 'text'
    if shape == 'rectangle' and style.get('rounded') == '1':
        shape = 'roundRect'
        if style.get('absoluteArcSize') == '1' and 'arcSize' in style:
            result['radius'] = max(0, min(float(style['arcSize']), geo['w'], geo['h'])) / 2
    kinds = {'rectangle': 'rect', 'roundRect': 'roundRect', 'ellipse': 'ellipse', 'rhombus': 'diamond', 'text': 'text'}
    if shape not in kinds:
        raise ValueError(f'unsupported shape {shape}')
    result['kind'] = kinds[shape]
    if 'runs' in obj:
        result['runs'] = obj['runs']
    else:
        result['text'] = obj['label']
    return result


def _composite(obj, parts):
    result = obj['geometry'].copy()
    if float(obj['style'].get('rotation', 0)):
        result['rotation'] = float(obj['style']['rotation']) % 360
    if 'axes' in parts:
        count = sum(k.startswith('bar-') for k in parts)
        expected = {'axes'} | {f'{k}-{i}' for i in range(count) for k in ('bar', 'value', 'label')}
        if not count or parts.keys() - {'title'} != expected:
            raise ValueError('incomplete column chart')
        result.update(_style(parts['label-0']))
        axis = _style(parts['axes'])
        result.update(kind='chart', fill=_style(parts['bar-0'])['fill'], stroke=axis['stroke'],
                      strokeWidth=axis['strokeWidth'], text=parts.get('title', {}).get('label', ''),
                      labels=[parts[f'label-{i}']['label'] for i in range(count)],
                      values=[float(parts[f'value-{i}']['label']) for i in range(count)])
    else:
        rows = sum(bool(re.fullmatch(r'r\d+c0', k)) for k in parts)
        cols = sum(bool(re.fullmatch(r'r0c\d+', k)) for k in parts)
        if not rows or not cols or len(parts) != rows*cols:
            raise ValueError('incomplete table')
        styles = [_style(c) for c in parts.values()]
        if any(s != styles[0] for s in styles):
            raise ValueError('mixed table cell styles')
        result.update(styles[0])
        result.update(kind='table', rows=[[parts[f'r{r}c{c}']['label'] for c in range(cols)] for r in range(rows)])
    return result


def _containers(page, objects):
    """Keep third-party child geometry local, including children of a visible box.

    In mxGraph a box can be a parent and an endpoint at once. In a scene the
    native group owns the children, and a frame inside it owns the connections.
    """
    children = defaultdict(list)
    endpoints = set()
    for ident, (parent, item) in page.objects.items():
        children[parent].append(ident)
        endpoints.update(item[k] for k in ('from', 'to') if k in item)

    targets = {}
    frames = {}
    for ident, (parent, item) in page.objects.items():
        obj = objects[ident]
        if 'scene_id' in obj or ident not in children or item.get('rotation'):
            continue
        if item['kind'] == 'group' and ident in endpoints:
            geo = obj['geometry']
            if min(geo['w'], geo['h']) <= 0:
                continue
            frame = dict(kind='rect', x=0, y=0, w=geo['w'], h=geo['h'],
                         fill='none', stroke='none', role='junction')
        elif item['kind'] in ('rect', 'roundRect'):
            frame = dict(item, x=0, y=0)
        else:
            continue
        name = ident + '-frame'
        while name in objects or name in page.names:
            name += '-frame'
        targets[ident] = name
        page.names[name] = name
        frames[name] = ident, dict(frame, id=name)
        children[ident].append(name)
        if item['kind'] != 'group':
            page.objects[ident] = parent, dict(kind='group', id=ident, native=True,
                                               x=item['x'], y=item['y'], items=[])

    # Paint each container's frame behind all its original children.
    page.objects = {**frames, **page.objects}
    for _, item in page.objects.values():
        for end in ('from', 'to'):
            if item.get(end) in targets:
                item[end] = targets[item[end]]
    _qualify_children(page, objects, children)


def _qualify_children(page, objects, children):
    """Name parents first, keeping a page cell 'g-x' distinct from child 'x' of 'g'."""
    pending = [i for i, (parent, _) in page.objects.items() if parent not in page.objects]
    while pending:
        parent = pending.pop()
        prefix = page.objects[parent][1]['id'] + '-'
        for ident in children.get(parent, ()):
            pending.append(ident)
            if 'scene_id' in objects.get(ident, {}):
                continue
            item = page.objects[ident][1]
            name = item['id']
            if not name.startswith(prefix):
                name = prefix + name.removeprefix(parent + '-')
            while name in page.names and page.names[name] != ident:
                name += '-child'
            page.names[name] = ident
            item['id'] = name


def read_diagram(source, page):
    _, model, _, _, _ = drawio.read_page(source, page)
    scale = float(model.get('pageScale', 1))
    result = NativePage(float(model.get('pageWidth', 850))*scale, float(model.get('pageHeight', 1100))*scale,
                        model.get('background', '#FFFFFF'))
    cells = drawio.cells(model)
    objects = {i: drawio.describe(i, *pair) for i, pair in cells.items()}
    parts = defaultdict(dict)
    children = set()
    for ident, obj in objects.items():
        parent = objects.get(obj['parent'])
        if not parent or parent['class'] != 'group':
            continue
        name = obj.get('binding', {}).get('part')
        suffix = '-' + parent.get('scene_id', parent['id'])
        if not name and ident.startswith('p-') and ident.endswith(suffix):
            name = ident[2:-len(suffix)]
        if name:
            parts[parent['id']][name] = obj
            children.add(ident)
    for ident, reason in audit_data(objects)['data_errors'].items():
        result.problem(ident, reason)
    for ident, obj in objects.items():
        if ident in children:
            continue
        if ident in parts or obj.get('scene_kind') in ('table', 'chart'):
            result.add(obj, lambda: _composite(obj, parts[ident]))
        else:
            result.add(obj, lambda: _item(obj, cells[ident][1], objects))
    _containers(result, objects)
    return result
