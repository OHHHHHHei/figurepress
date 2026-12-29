"""Read editable mxGraph shapes, terminals and FigurePress data groups."""

from base64 import b64decode
from collections import defaultdict
import re
from urllib.parse import unquote
import zlib

import drawio_read as drawio
import vector_path
from drawio_data import audit_data
from native_scene import NativePage, line_fields
from scene import SIDES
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


def _edge(obj):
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
        if 'fp'+key+'Side' in style:
            fields[key+'Side'] = style['fp'+key+'Side']
            fields[key+'Offset'] = float(style['fp'+key+'Offset'])
        elif port+'X' in style and port+'Y' in style:
            xy = (float(style[port+'X']), float(style[port+'Y']))
            side = next((k for k, v in SIDES.items() if v == xy), None)
            if side is None:
                raise ValueError(f'unsupported {port} port {xy}')
            fields[key+'Side'] = side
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


def _item(obj, cell):
    style, geo = obj['style'], obj['geometry']
    if obj['class'] == 'edge':
        return _edge(obj)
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
            result.add(obj, lambda: _item(obj, cells[ident][1]))
    return result
