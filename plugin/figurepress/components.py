"""Parameterized research motifs, expressed entirely as ordinary FigurePress primitives."""

from fields import STYLE, _fields, _list, _number, _size


_BASE = {'kind', 'id', 'x', 'y', 'w', 'h'} | STYLE


def _count(value):
    if type(value) is not int or value <= 0:
        raise ValueError('layer counts must be positive integers')
    return value


def _network(raw, name, x, y, style, theme):
    _fields(raw, _BASE | {'layers', 'gap', 'siblingGap', 'edgeStyle'}, 'neuralNetwork')
    layers = [_count(v) for v in _list(raw.get('layers'), 'layers')]
    w, h = _size(raw.get('w', 24), 'w'), _size(raw.get('h', 24), 'h')
    dx = w + _size(raw.get('gap', 60), 'gap')
    dy = h + _size(raw.get('siblingGap', 12), 'siblingGap')
    edge_style = raw.get('edgeStyle', {})
    _fields(edge_style, {'stroke', 'strokeWidth', 'arrow', 'dashed'}, 'edgeStyle')
    largest = max(layers)
    nodes, previous = [], []
    for i, count in enumerate(layers, 1):
        current = []
        top = y+(largest-count)*dy/2
        for j in range(count):
            ident = f'{name}-{i}-{j+1}'
            current.append(ident)
            nodes.append(dict(style, id=ident, kind='ellipse', x=x+(i-1)*dx, y=top+j*dy, w=w, h=h))
            for src in previous:
                yield {'id': f'{src}-to-{i}-{j+1}', 'kind': 'line', 'from': src, 'to': ident,
                       'fromSide': 'right', 'toSide': 'left', 'stroke': theme.network_edge, 'strokeWidth': 1, **edge_style}
        previous = current
    yield from nodes


def _feature_map(raw, name, x, y, style, theme):
    _fields(raw, _BASE | {'count', 'dx', 'dy', 'text'}, 'featureMap')
    count = _count(raw.get('count', 3))
    dx, dy = _number(raw.get('dx', 7), 'dx'), _number(raw.get('dy', 6), 'dy')
    for i in reversed(range(count)):
        yield dict(style, id=f'{name}-{i+1}', kind='rect', stack=name, x=x+i*dx, y=y+(count-1-i)*dy,
                   w=raw.get('w', 72), h=raw.get('h', 52), text=raw.get('text', '') if i == 0 else '')


def _attention(raw, name, x, y, style, theme):
    _fields(raw, _BASE | {'gap', 'siblingGap', 'direction', 'edgeStyle', 'shape'}, 'attention')
    nodes = [
        {'id': f'{name}-q', 'text': 'Q'}, {'id': f'{name}-k', 'text': 'K'}, {'id': f'{name}-v', 'text': 'V'},
        {'id': f'{name}-scores', 'runs': [{'text': 'QK'}, {'text': 'T', 'script': 'super'}]},
        {'id': f'{name}-scale', 'runs': [{'text': '÷ √d'}, {'text': 'k', 'script': 'sub'}]},
        {'id': f'{name}-softmax', 'text': 'Softmax'}, {'id': f'{name}-output', 'text': '× V'},
    ]
    value_edge = {'from': 3, 'to': 7, 'toSide': 'right' if raw.get('direction') == 'vertical' else 'bottom'}
    # A skip edge carries V to the weighted sum, avoiding the score/softmax branch.
    yield {**style, 'kind': 'graph', 'layout': 'layered', 'id': name, 'x': x, 'y': y,
           'w': raw.get('w', 86), 'h': raw.get('h', 40), 'shape': raw.get('shape', theme.process_shape),
           'direction': raw.get('direction', 'horizontal'), 'gap': raw.get('gap', 30),
           'siblingGap': raw.get('siblingGap', 18), 'edgeStyle': raw.get('edgeStyle', {}),
           'nodes': nodes,
           'edges': [[1, 4], [2, 4], [4, 5], [5, 6], [6, 7], value_edge]}


COMPONENTS = {'neuralNetwork': _network, 'featureMap': _feature_map, 'attention': _attention}


def component(raw, name, x, y, theme):
    factory = COMPONENTS[raw['kind']]
    style = {k: raw[k] for k in STYLE if k in raw}
    if theme.component_fill:
        style.setdefault('fill', theme.component_fill)
    yield from factory(raw, name, x, y, style, theme)
