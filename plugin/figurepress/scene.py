"""Validate a figure once, then resolve its attached line endpoints in pixels."""

import math
import re
from pathlib import Path

from xml_text import INVALID_XML_CHARS, normalize_newlines


BOXES = {'rect', 'roundRect', 'ellipse', 'diamond', 'text', 'table', 'chart', 'image'}
KINDS = BOXES | {'line', 'polyline'}
SIDES = {'left': (0, 0.5), 'right': (1, 0.5), 'top': (0.5, 0), 'bottom': (0.5, 1)}
STYLE = {'fill', 'stroke', 'strokeWidth', 'textColor', 'fontSize', 'fontFamily', 'bold', 'align'}
_HEX = re.compile(r'#[0-9a-fA-F]{6}\Z')
_EXTRA = {
    'line': {'x1', 'y1', 'x2', 'y2', 'from', 'to', 'fromSide', 'toSide', 'arrow'},
    'polyline': {'points', 'arrow', 'closed'}, 'table': {'rows'},
    'chart': {'labels', 'values'}, 'image': {'src'},
}


def _fields(obj, allowed, where):
    if not isinstance(obj, dict):
        raise ValueError(f'{where} must be an object')
    extra = obj.keys() - allowed
    if extra:
        raise ValueError(f'{where}: unknown field(s) {", ".join(sorted(extra))}')


def _text(value, label):
    if not isinstance(value, str) or INVALID_XML_CHARS.search(value):
        raise ValueError(f'{label} must be text containing valid XML characters')
    return normalize_newlines(value)


def _number(value, label):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError(f'{label} must be a finite number')
    return value


def _size(value, label):
    value = _number(value, label)
    if value <= 0:
        raise ValueError(f'{label} must be positive')
    return value


def _bool(value, label):
    if not isinstance(value, bool):
        raise ValueError(f'{label} must be true or false')
    return value


def _color(value, label, allow_none=True):
    if allow_none and value == 'none':
        return value
    if not isinstance(value, str) or not _HEX.fullmatch(value):
        raise ValueError(f'{label} must be a #RRGGBB color' + (' or none' if allow_none else ''))
    return value.upper()


def _style(obj, kind):
    fill = {'rect': '#FFFFFF', 'roundRect': '#FFFFFF', 'ellipse': '#FFFFFF', 'diamond': '#FFFFFF',
            'table': '#FFFFFF', 'chart': '#27857E'}.get(kind, 'none')
    stroke = 'none' if kind in ('text', 'image') else '#334155'
    family = _text(obj.get('fontFamily', 'Arial'), 'fontFamily')
    if not family.strip() or ';' in family or '\n' in family:
        raise ValueError('fontFamily must be a single font family without a semicolon')
    align = obj.get('align', 'left' if kind == 'text' else 'center')
    if align not in ('left', 'center', 'right'):
        raise ValueError('align must be left, center, or right')
    weight = _number(obj.get('strokeWidth', 1.5), 'strokeWidth')
    if weight < 0:
        raise ValueError('strokeWidth must be zero or positive')
    return {'fill': _color(obj.get('fill', fill), 'fill'), 'stroke': _color(obj.get('stroke', stroke), 'stroke'),
            'strokeWidth': weight, 'fontFamily': family, 'fontSize': _size(obj.get('fontSize', 16), 'fontSize'),
            'bold': _bool(obj.get('bold', False), 'bold'), 'align': align,
            'textColor': _color(obj.get('textColor', '#172B3A'), 'textColor', False)}


def _list(value, label):
    if not isinstance(value, list) or not value:
        raise ValueError(f'{label} must be a nonempty array')
    return value


def port_position(item, side):
    fx, fy = SIDES[side]
    return item['x'] + fx*item['w'], item['y'] + fy*item['h']


def _item(raw, defaults, base_dir):
    kind = raw.get('kind')
    if not isinstance(kind, str) or kind not in KINDS:
        raise ValueError(f'unknown kind {kind!r}; choose from {", ".join(sorted(KINDS))}')
    allowed = {'kind', 'id', 'text'} | STYLE | _EXTRA.get(kind, set())
    if kind in BOXES:
        allowed |= {'x', 'y', 'w', 'h'}
    _fields(raw, allowed, kind)
    ident = _text(raw.get('id'), 'id')
    if not ident.strip() or any(c in ident for c in '\t\n'):
        raise ValueError('id must be a nonempty, single-line identifier')
    item = {'id': ident, 'kind': kind, **_style({**defaults, **raw}, kind), 'text': _text(raw.get('text', ''), 'text')}
    if item['text'] and kind in ('line', 'polyline', 'table', 'image'):
        raise ValueError(f'use a separate text object for a {kind} label')
    if kind in BOXES:
        item.update(x=_number(raw.get('x'), 'x'), y=_number(raw.get('y'), 'y'),
                    w=_size(raw.get('w'), 'w'), h=_size(raw.get('h'), 'h'))
    if kind == 'line':
        item['arrow'] = _bool(raw.get('arrow', False), 'arrow')
        for end, n in [('from', 1), ('to', 2)]:
            if end in raw:
                item[end] = _text(raw[end], end)
                if f'x{n}' in raw or f'y{n}' in raw:
                    raise ValueError(f'use {end} or explicit endpoint coordinates, not both')
                if end + 'Side' in raw:
                    side = raw[end + 'Side']
                    if not isinstance(side, str) or side not in SIDES:
                        raise ValueError(f'{end}Side must be left, right, top, or bottom')
                    item[end + 'Side'] = side
            else:
                if end + 'Side' in raw:
                    raise ValueError(f'{end}Side requires a {end} id')
                for axis in ('x', 'y'):
                    key = axis + str(n)
                    item[key] = _number(raw.get(key), key)
    elif kind == 'polyline':
        points = _list(raw.get('points'), 'points')
        closed = _bool(raw.get('closed', False), 'closed')
        if len(points) < (3 if closed else 2) or any(not isinstance(p, list) or len(p) != 2 for p in points):
            raise ValueError('points needs at least two [x,y] pairs, or three for a closed polygon')
        item.update(points=[[_number(x, 'point x'), _number(y, 'point y')] for x, y in points],
                    closed=closed, arrow=_bool(raw.get('arrow', False), 'arrow'))
        if closed and item['arrow']:
            raise ValueError('arrows require an open path')
    elif kind == 'table':
        rows = _list(raw.get('rows'), 'rows')
        if not all(isinstance(r, list) and r and len(r) == len(rows[0]) for r in rows):
            raise ValueError('rows must be a rectangular array of text cells')
        item['rows'] = [[_text(cell, 'cell') for cell in row] for row in rows]
    elif kind == 'chart':
        item['labels'] = [_text(v, 'label') for v in _list(raw.get('labels'), 'labels')]
        item['values'] = [_number(v, 'value') for v in _list(raw.get('values'), 'values')]
        if len(item['labels']) != len(item['values']) or any(v < 0 for v in item['values']):
            raise ValueError('supply one nonnegative value per label for the column chart')
    elif kind == 'image':
        path = base_dir / _text(raw.get('src'), 'src')
        data = path.read_bytes()
        if data.startswith(b'\x89PNG\r\n\x1a\n'):
            mime = 'image/png'
        elif data.startswith(b'\xff\xd8\xff'):
            mime = 'image/jpeg'
        else:
            raise ValueError('src must point to a PNG or JPEG image')
        item.update(data=data, mime=mime)
    return item


def _endpoints(line, objects):
    centers = []
    for end, n in [('from', 1), ('to', 2)]:
        if end in line:
            target = objects.get(line[end])
            if target is None or target['kind'] not in BOXES:
                raise ValueError(f'{line["id"]}: {end} must reference a box, found {line[end]!r}')
            centers.append((target['x'] + target['w']/2, target['y'] + target['h']/2))
        else:
            centers.append((line[f'x{n}'], line[f'y{n}']))
    for index, end in enumerate(('from', 'to')):
        if end not in line:
            continue
        target = objects[line[end]]
        dx, dy = (other - own for own, other in zip(centers[index], centers[1-index]))
        if abs(dx) * target['h'] >= abs(dy) * target['w']:
            auto = 'right' if dx >= 0 else 'left'
        else:
            auto = 'bottom' if dy >= 0 else 'top'
        side = line.setdefault(end + 'Side', auto)
        line[f'x{index+1}'], line[f'y{index+1}'] = port_position(target, side)


def normalize(scene, base_dir=None):
    _fields(scene, {'width', 'height', 'items', 'background', 'defaults'}, 'scene')
    width, height = (_size(scene.get(k), k) for k in ('width', 'height'))
    background = _color(scene.get('background', '#FFFFFF'), 'background', False)
    defaults = scene.get('defaults', {})
    _fields(defaults, STYLE, 'defaults')
    base = Path(base_dir) if base_dir is not None else Path.cwd()
    objects = {}
    for index, raw in enumerate(_list(scene.get('items'), 'items')):
        if not isinstance(raw, dict):
            raise ValueError(f'items[{index}] must be an object')
        try:
            item = _item(raw, defaults, base)
            if item['id'] in objects:
                raise ValueError(f'duplicate id {item["id"]!r}')
        except ValueError as exc:
            raise ValueError(f'items[{index}] ({raw.get("id", "?")}): {exc}') from exc
        objects[item['id']] = item
    for item in objects.values():
        if item['kind'] == 'line':
            _endpoints(item, objects)
    return {'width': width, 'height': height, 'background': background, 'items': list(objects.values())}
