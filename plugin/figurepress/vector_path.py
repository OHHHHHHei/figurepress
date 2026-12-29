"""Absolute SVG path commands shared by the scene, SVG, draw.io and DrawingML."""

from functools import lru_cache
import math
import re

from fields import _text


ARITY = {'M': 1, 'L': 1, 'Q': 2, 'C': 3, 'Z': 0}
DRAWINGML = {'M': 'moveTo', 'L': 'lnTo', 'Q': 'quadBezTo', 'C': 'cubicBezTo', 'Z': 'close'}
STENCIL = {'M': 'move', 'L': 'line', 'Q': 'quad', 'C': 'curve', 'Z': 'close'}
_TOKEN = re.compile(r'[MLQCZz]|[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?|[^\s,]')


def commands(data):
    return _parse(_text(data, 'path d'))


@lru_cache(maxsize=128)
def _parse(data):
    """Return (operation, point tuples). Repeated coordinates inherit the last command."""
    tokens = _TOKEN.findall(data)
    result = []
    op = None
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if token.isalpha():
            op = 'Z' if token == 'z' else token
            index += 1
        if op not in ARITY or (not result and op != 'M'):
            raise ValueError('Unsupported SVG path. Use absolute M, L, Q, C and Z')
        if result and result[-1][0] == 'M' and op in ('M', 'Z'):
            raise ValueError('Empty path segment')
        end = index + 2 * ARITY[op]
        try:
            numbers = list(map(float, tokens[index:end]))
        except ValueError as exc:
            raise ValueError(f'Invalid path coordinates for {op}') from exc
        if end > len(tokens) or not all(map(math.isfinite, numbers)):
            raise ValueError(f'Invalid path coordinates for {op}')
        result.append((op, tuple(zip(numbers[::2], numbers[1::2]))))
        index = end
        if op == 'Z':
            op = None
        elif op == 'M':
            op = 'L'
    if not result or result[-1][0] == 'M':
        raise ValueError('A path must contain at least one segment')
    return tuple(result)


def native_path(data, style):
    """Reject unsupported geometry while the native importer can still isolate the object."""
    ops = commands(data)
    if style.get('fill', 'none') != 'none' and not closed(ops):
        raise ValueError('open path with a fill')
    return dict(kind='path', d=data, **style)


def closed(ops):
    """Filled subpaths each require a closing segment."""
    return ops[-1][0] == 'Z' and all(prev[0] == 'Z' for prev, curr in zip(ops, ops[1:]) if curr[0] == 'M')


def serialize(ops):
    return ' '.join(op + ''.join(f' {x:.12g} {y:.12g}' for x, y in points) for op, points in ops)


def transform(data, dx, dy, scale=1):
    return serialize((op, [(x*scale+dx, y*scale+dy) for x, y in points]) for op, points in commands(data))


def vertices(data):
    return [point for _, points in commands(data) for point in points]


def _extrema(values):
    """Evaluate Bézier coordinates at derivative roots inside the segment."""
    if len(values) == 3:
        p, q, r = values
        d = p - 2*q + r
        roots = [(p-q)/d] if d else []
    else:
        p, q, r, s = values
        a, b, c = -p+3*q-3*r+s, 2*(p-2*q+r), q-p
        if a:
            disc = b*b - 4*a*c
            roots = [(-b+sign*math.sqrt(disc))/(2*a) for sign in (-1, 1)] if disc >= 0 else []
        else:
            roots = [-c/b] if b else []
    for t in roots:
        if 0 < t < 1:
            row = values
            while len(row) > 1:
                row = [(1-t)*x + t*y for x, y in zip(row, row[1:])]
            yield row[0]


def visible_bounds(data):
    axes = ([], [])
    for op, points in commands(data):
        if op == 'Z':
            current = start
            continue
        if op == 'M':
            start = points[0]
        for axis, values in enumerate(axes):
            values.append(points[-1][axis])
            if len(points) > 1:
                values.extend(_extrema([current[axis], *(p[axis] for p in points)]))
        current = points[-1]
    xs, ys = axes
    return min(xs), min(ys), max(xs), max(ys)
