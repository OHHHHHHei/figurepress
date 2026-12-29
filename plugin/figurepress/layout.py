"""Expand compact layouts to ordinary, independently editable scene objects."""

from math import ceil

from components import COMPONENTS, component
from composition import Sizing, arrange
from fields import STYLE, _fields, _list, _number, _size, _text
from groups import bounds, translate, union
from plots import plot_group
from routing import layered
from themes import CLASSIC


_BASE = {'kind', 'id', 'x', 'y'}
_BOX = _BASE | STYLE | {'w', 'h'}


def _count(value, key):
    if type(value) is not int or value < 1:
        raise ValueError(f'{key} must be a positive integer')
    return value


def _palette(raw, columns, theme):
    fills = _list(raw.get('fills', [raw.get('fill', theme.matrix)]), 'fills')
    if len(fills) not in (1, columns):
        raise ValueError('fills needs one color or one per column')
    return fills * columns if len(fills) == 1 else fills


def _matrix(raw, ident, x, y, style, theme, sizing):
    _fields(raw, _BOX | {'rows', 'columns', 'gapX', 'gapY', 'fills'}, 'matrix')
    rows = _count(raw.get('rows', 1), 'rows')
    cols = _count(raw.get('columns'), 'columns')
    w, h = _size(raw.get('w', 16), 'w'), _size(raw.get('h', 16), 'h')
    dx, dy = w + _number(raw.get('gapX', 0), 'gapX'), h + _number(raw.get('gapY', 0), 'gapY')
    palette = _palette(raw, cols, theme)
    for r in range(rows):
        for c, fill in enumerate(palette):
            yield {**style, 'id': f'{ident}-{r+1}-{c+1}', 'kind': 'rect', 'x': x+c*dx, 'y': y+r*dy,
                   'w': w, 'h': h, 'fill': fill}


def _distribution(raw, ident, x, y, style, theme, sizing):
    _fields(raw, _BOX | {'values', 'gap', 'fills'}, 'distribution')
    values = [_number(v, 'value') for v in _list(raw.get('values'), 'values')]
    if min(values) < 0 or max(values) <= 0:
        raise ValueError('distribution needs nonnegative values and at least one positive value')
    gap = _number(raw.get('gap', 4), 'gap')
    w = _size((_size(raw.get('w'), 'w') - gap*(len(values)-1))/len(values), 'bar width')
    h = _size(raw.get('h'), 'h')
    scale = h / max(values)
    for i, (v, color) in enumerate(zip(values, _palette(raw, len(values), theme))):
        if v:
            yield {**style, 'kind': 'rect', 'id': f'{ident}-bar-{i+1}', 'fill': color,
                   'x': x+i*(w+gap), 'y': y+h-v*scale, 'w': w, 'h': v*scale}


def _flow(raw, ident, x, y, style, theme, sizing):
    graph = raw['kind'] == 'graph'
    allowed = _BOX | {'nodes', 'shape', 'gap', 'direction', 'edgeStyle', 'fit', 'wrap'}
    if graph:
        allowed |= {'edges', 'layout', 'siblingGap'}
    _fields(raw, allowed, raw['kind'])
    fit = raw.get('fit', False)
    if type(fit) is not bool:
        raise ValueError('fit must be true or false')
    direction = raw.get('direction', 'horizontal')
    if direction not in ('horizontal', 'vertical'):
        raise ValueError('direction must be horizontal or vertical')
    mode = raw.get('layout', 'linear')
    if mode not in ('linear', 'layered'):
        raise ValueError('layout must be linear or layered')
    gap = _number(raw.get('gap', 32), 'gap')
    base = {**style, 'kind': raw.get('shape', 'ellipse' if graph else theme.process_shape),
            'w': raw.get('w', 40 if graph else 120), 'h': raw.get('h', 40)}
    if 'wrap' in raw:
        base['wrap'] = raw['wrap']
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
        if fit or box.get('wrap'):
            box = sizing.fit(sizing.dimensions(box))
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


def _group(raw, ident, x, y, theme, sizing):
    repeat = raw['kind'] == 'repeat'
    options = {'count', 'dx', 'dy'} if repeat else set()
    if not repeat and 'layout' in raw:
        options = {'layout', 'gap', 'align'}
    _fields(raw, _BASE | {'items', 'native'} | options, raw['kind'])
    count = _count(raw.get('count') if repeat else 1, 'count')
    dx, dy = _number(raw.get('dx', 0), 'dx'), _number(raw.get('dy', 0), 'dy')
    native = raw.get('native', False)
    if type(native) is not bool:
        raise ValueError('native must be a boolean')
    items = _list(raw.get('items'), 'items')
    children = None
    reusable = not sizing.overrides
    for i in range(count):
        prefix = f'{ident}-{i+1}-' if repeat else f'{ident}-'
        if children is None or not reusable:
            local = sizing.nested(prefix)
            blocks = (expand(child, theme, local) for child in items)
            if 'layout' in raw:
                children = list(arrange(raw, blocks, local))
            else:
                children = [part for block in blocks for part in block]
            if repeat and reusable:
                # Plot axes and traces carry the fully qualified bus ID of their copy.
                reusable = not any('bus' in child for _, child in children)
        for parents, child in children:
            path = ((prefix[:-1],) if native else ()) + tuple(prefix + name for name in parents)
            yield path, translate(child, prefix, x+i*dx, y+i*dy)


_LAYOUTS = {'matrix': _matrix, 'distribution': _distribution, 'graph': _flow, 'pipeline': _flow}
_COMPACT = _LAYOUTS.keys() | COMPONENTS.keys() | {'group', 'repeat', 'linePlot', 'legend'}
_MARGIN = 24


def root_items(scene):
    """Give unpositioned modules a margin on a content-sized canvas."""
    items = _list(scene.get('items'), 'items')
    if 'width' in scene or 'height' in scene:
        return items
    def positioned(item):
        kind = item.get('kind') if isinstance(item, dict) else None
        if isinstance(kind, str) and kind in _COMPACT:
            return {'x': _MARGIN, 'y': _MARGIN, **item}
        return item

    return [positioned(item) for item in items]


def canvas_size(objects):
    """Keep the coordinate origin fixed and fit the far edges, including rotated boxes."""
    x, y, w, h = union(bounds(item) for item in objects)
    # PowerPoint slides must be at least one inch on each axis.
    return max(96, ceil(x + w + _MARGIN)), max(96, ceil(y + h + _MARGIN))


def expand(raw, theme=CLASSIC, sizing=None):
    """Yield (native group path, primitive) pairs in paint order."""
    if not isinstance(raw, dict):
        raise ValueError('each item must be an object')
    if sizing is None:
        sizing = Sizing({}, {}, {})
    kind = raw.get('kind')
    if not isinstance(kind, str) or kind not in _COMPACT:
        yield (), raw
        return
    ident = _text(raw.get('id'), 'id')
    if not ident.strip():
        raise ValueError('layout needs a nonempty id')
    x, y = _number(raw.get('x', 0), 'x'), _number(raw.get('y', 0), 'y')
    if kind in ('linePlot', 'legend'):
        yield from _group(plot_group(raw, theme, sizing), ident, x, y, theme, sizing)
    elif kind in COMPONENTS:
        for child in component(raw, ident, x, y, theme):
            yield from expand(child, theme, sizing)
    elif kind in ('group', 'repeat'):
        yield from _group(raw, ident, x, y, theme, sizing)
    else:
        style = {k: raw[k] for k in STYLE if k in raw}
        for primitive in _LAYOUTS[kind](raw, ident, x, y, style, theme, sizing):
            yield (), primitive
