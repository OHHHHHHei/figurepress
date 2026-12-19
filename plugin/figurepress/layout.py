"""Expand compact layouts to ordinary, independently editable scene objects."""

from components import COMPONENTS, component
from routing import layered
from fields import STYLE, _fields, _list, _number, _point, _size, _text


_BASE = {'kind', 'id', 'x', 'y'}
_BOX = _BASE | STYLE | {'w', 'h'}


def _count(value, key):
    if type(value) is not int or value < 1:
        raise ValueError(f'{key} must be a positive integer')
    return value


def _palette(raw, columns):
    fills = _list(raw.get('fills', [raw.get('fill', '#D4E3EB')]), 'fills')
    if len(fills) not in (1, columns):
        raise ValueError('fills needs one color or one per column')
    return fills * columns if len(fills) == 1 else fills


def _matrix(raw, ident, x, y, style):
    _fields(raw, _BOX | {'rows', 'columns', 'gapX', 'gapY', 'fills'}, 'matrix')
    rows = _count(raw.get('rows', 1), 'rows')
    cols = _count(raw.get('columns'), 'columns')
    w, h = _size(raw.get('w', 16), 'w'), _size(raw.get('h', 16), 'h')
    dx, dy = w + _number(raw.get('gapX', 0), 'gapX'), h + _number(raw.get('gapY', 0), 'gapY')
    palette = _palette(raw, cols)
    for r in range(rows):
        for c, fill in enumerate(palette):
            yield {**style, 'id': f'{ident}-{r+1}-{c+1}', 'kind': 'rect', 'x': x+c*dx, 'y': y+r*dy,
                   'w': w, 'h': h, 'fill': fill}


def _distribution(raw, ident, x, y, style):
    _fields(raw, _BOX | {'values', 'gap', 'fills'}, 'distribution')
    values = [_number(v, 'value') for v in _list(raw.get('values'), 'values')]
    if min(values) < 0 or max(values) <= 0:
        raise ValueError('distribution needs nonnegative values and at least one positive value')
    gap = _number(raw.get('gap', 4), 'gap')
    w = _size((_size(raw.get('w'), 'w') - gap*(len(values)-1))/len(values), 'bar width')
    h = _size(raw.get('h'), 'h')
    scale = h / max(values)
    for i, (v, color) in enumerate(zip(values, _palette(raw, len(values)))):
        if v:
            yield {**style, 'kind': 'rect', 'id': f'{ident}-bar-{i+1}', 'fill': color,
                   'x': x+i*(w+gap), 'y': y+h-v*scale, 'w': w, 'h': v*scale}


def _flow(raw, ident, x, y, style):
    graph = raw['kind'] == 'graph'
    allowed = _BOX | {'nodes', 'shape', 'gap', 'direction', 'edgeStyle'}
    if graph:
        allowed |= {'edges', 'layout', 'siblingGap'}
    _fields(raw, allowed, raw['kind'])
    direction = raw.get('direction', 'horizontal')
    if direction not in ('horizontal', 'vertical'):
        raise ValueError('direction must be horizontal or vertical')
    mode = raw.get('layout', 'linear')
    if mode not in ('linear', 'layered'):
        raise ValueError('layout must be linear or layered')
    gap = _number(raw.get('gap', 32), 'gap')
    base = {**style, 'kind': raw.get('shape', 'ellipse' if graph else 'roundRect'),
            'w': raw.get('w', 40 if graph else 120), 'h': raw.get('h', 40)}
    nodes = []
    for i, node in enumerate(_list(raw.get('nodes'), 'nodes'), 1):
        if isinstance(node, str):
            node = {'text': node}
        if not isinstance(node, dict):
            raise ValueError('each node must be a label or a box')
        box = {**base, 'id': f'{ident}-{i}', **node}
        for key in ('w', 'h'):
            _size(box[key], key)
        _text(box['id'], 'node id')
        nodes.append(box)

    def endpoint(value):
        if isinstance(value, str):
            return value
        if type(value) is int and 1 <= value <= len(nodes):
            return nodes[value-1]['id']
        raise ValueError('edge endpoint must be a node ID or a 1-based node index')

    edges = raw.get('edges', []) if graph else [[i, i+1] for i in range(1, len(nodes))]
    if not isinstance(edges, list):
        raise ValueError('edges must be an array')
    edge_style = raw.get('edgeStyle', {})
    _fields(edge_style, {'stroke', 'strokeWidth', 'dashed', 'arrow'}, 'edgeStyle')
    lines = []
    for i, edge in enumerate(edges, 1):
        if isinstance(edge, list) and len(edge) == 2:
            edge = {'from': edge[0], 'to': edge[1]}
        if not isinstance(edge, dict):
            raise ValueError('each edge needs a [from,to] pair or a line object')
        lines.append({'id': f'{ident}-edge-{i}', 'arrow': True, **edge_style, **edge, 'kind': 'line',
                      'from': endpoint(edge.get('from')), 'to': endpoint(edge.get('to'))})
    if mode == 'layered':
        layered(nodes, lines, (x, y), direction, gap, _number(raw.get('siblingGap', 24), 'siblingGap'))
    else:
        _linear(nodes, direction, x, y, gap)
    yield from nodes
    yield from lines


def _linear(nodes, direction, x, y, gap):
    # Align the cross-axis centers, including for mixed-size nodes.
    axis, size, cross, depth = ('x', 'w', 'y', 'h') if direction == 'horizontal' else ('y', 'h', 'x', 'w')
    pos, offset = (x, y) if axis == 'x' else (y, x)
    center = offset + max(n[depth] for n in nodes)/2
    for node in nodes:
        node.setdefault(axis, pos)
        node.setdefault(cross, center-node[depth]/2)
        pos = _number(node[axis], axis) + node[size] + gap


def translate(item, prefix, dx, dy):
    item = {**item, 'id': prefix + _text(item.get('id'), 'id')}
    for field in ('from', 'to', 'stack'):
        if field in item:
            item[field] = prefix + _text(item[field], field)
    for key, shift in (('x', dx), ('y', dy)):
        for suffix in ('', '1', '2'):
            if key + suffix in item:
                item[key + suffix] = _number(item[key + suffix], key) + shift

    def move(value):
        px, py = _point(value, 'point')
        return [px+dx, py+dy]

    for key in ('points', 'via'):
        if key in item:
            item[key] = [move(p) for p in _list(item[key], key)]
    if 'control' in item:
        item['control'] = move(item['control'])
    return item


def _group(raw, ident, x, y):
    repeat = raw['kind'] == 'repeat'
    _fields(raw, _BASE | {'items', 'native'} | ({'count', 'dx', 'dy'} if repeat else set()), raw['kind'])
    count = _count(raw.get('count') if repeat else 1, 'count')
    dx, dy = _number(raw.get('dx', 0), 'dx'), _number(raw.get('dy', 0), 'dy')
    native = raw.get('native', False)
    if type(native) is not bool:
        raise ValueError('native must be a boolean')
    children = [p for child in _list(raw.get('items'), 'items') for p in expand(child)]
    for i in range(count):
        prefix = f'{ident}-{i+1}-' if repeat else f'{ident}-'
        for parents, child in children:
            path = ((prefix[:-1],) if native else ()) + tuple(prefix + name for name in parents)
            yield path, translate(child, prefix, x+i*dx, y+i*dy)


_LAYOUTS = {'matrix': _matrix, 'distribution': _distribution, 'graph': _flow, 'pipeline': _flow}
_COMPACT = _LAYOUTS.keys() | COMPONENTS.keys() | {'group', 'repeat'}


def expand(raw):
    """Yield (native group path, primitive) pairs in paint order."""
    if not isinstance(raw, dict):
        raise ValueError('each item must be an object')
    kind = raw.get('kind')
    if not isinstance(kind, str) or kind not in _COMPACT:
        yield (), raw
        return
    ident = _text(raw.get('id'), 'id')
    if not ident.strip():
        raise ValueError('layout needs a nonempty id')
    x, y = _number(raw.get('x', 0), 'x'), _number(raw.get('y', 0), 'y')
    if kind in COMPONENTS:
        for child in component(raw, ident, x, y):
            yield from expand(child)
    elif kind in ('group', 'repeat'):
        yield from _group(raw, ident, x, y)
    else:
        style = {k: raw[k] for k in STYLE if k in raw}
        for primitive in _LAYOUTS[kind](raw, ident, x, y, style):
            yield (), primitive
