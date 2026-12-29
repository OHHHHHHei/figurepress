"""Validate a figure once, then resolve its attached line endpoints in pixels."""

from base64 import b64decode
import math
import re
from pathlib import Path

from fields import ROLES, STYLE, _bool, _text_runs, _fields, _list, _number, _point, _size, _text, is_guide
from labels import connector_label, wrap_text
from layout import canvas_size, expand, root_items
from composition import Sizing
from lanes import Lanes, allocate_ports
from data_bindings import datasets, materialize
from routing import route
from scene_schema import validate_version
from themes import CLASSIC, scene_theme
import vector_path


SHAPES = {'rect', 'roundRect', 'ellipse', 'diamond'}
BOXES = SHAPES | {'text', 'table', 'chart', 'image'}
KINDS = BOXES | {'line', 'polyline', 'path'}
SIDES = {'left': (0, 0.5), 'right': (1, 0.5), 'top': (0.5, 0), 'bottom': (0.5, 1)}
_HEX = re.compile(r'#[0-9a-fA-F]{6}\Z')
_EXTRA = {
    'rect': {'stack'}, 'roundRect': {'radius'}, 'path': {'d', 'dashed'},
    'line': {'plotDataset', 'label', 'labelOffset', 'labelPosition', 'x1', 'y1', 'x2', 'y2', 'from', 'to', 'fromSide', 'toSide', 'arrow', 'via', 'control', 'dashed', 'route', 'bus', 'fromOffset', 'toOffset'},
    'polyline': {'points', 'arrow', 'closed', 'dashed'}, 'table': {'rows'},
    'chart': {'labels', 'values'}, 'image': {'src'},
}


def _color(value, label, allow_none=True):
    if allow_none and value == 'none':
        return value
    if not isinstance(value, str) or not _HEX.fullmatch(value):
        raise ValueError(f'{label} must be a #RRGGBB color' + (' or none' if allow_none else ''))
    return value.upper()


def _style(obj, kind, theme=CLASSIC):
    fill = {'rect': '#FFFFFF', 'roundRect': '#FFFFFF', 'ellipse': '#FFFFFF', 'diamond': '#FFFFFF',
            'table': '#FFFFFF', 'chart': theme.chart}.get(kind, 'none')
    stroke = 'none' if kind in ('text', 'image') else theme.stroke
    family = _text(obj.get('fontFamily', 'Arial'), 'fontFamily')
    if not family.strip() or ';' in family or '\n' in family:
        raise ValueError('fontFamily must be a single font family without a semicolon')
    align = obj.get('align', 'left' if kind == 'text' else 'center')
    if align not in ('left', 'center', 'right'):
        raise ValueError('align must be left, center, or right')
    weight = _number(obj.get('strokeWidth', 1.5), 'strokeWidth')
    if weight < 0:
        raise ValueError('strokeWidth must be zero or positive')
    return {'fill': _color(theme.resolve_color(obj.get('fill', fill)), 'fill'),
            'stroke': _color(theme.resolve_color(obj.get('stroke', stroke)), 'stroke'),
            'strokeWidth': weight, 'fontFamily': family, 'fontSize': _size(obj.get('fontSize', 16), 'fontSize'),
            'bold': _bool(obj.get('bold', False), 'bold'), 'italic': _bool(obj.get('italic', False), 'italic'), 'align': align,
            'textColor': _color(theme.resolve_color(obj.get('textColor', theme.text)), 'textColor', False)}


def port_factors(item, side, offset=0.5):
    if offset == 0.5:
        return SIDES[side]
    # Place the port on the outline, including for nonrectangular nodes.
    depth = 0.0
    if item.get('kind') == 'ellipse':
        depth = 0.5 - math.sqrt(offset * (1-offset))
    elif item.get('kind') == 'diamond':
        depth = abs(offset-0.5)
    fixed = depth if side in ('top', 'left') else 1-depth
    return (fixed, offset) if side in ('left', 'right') else (offset, fixed)


def rotate_point(x, y, angle, cx, cy):
    """Rotate a point clockwise in screen coordinates around a pivot."""
    radians = math.radians(angle)
    c, s = math.cos(radians), math.sin(radians)
    return cx + c*(x-cx) - s*(y-cy), cy + s*(x-cx) + c*(y-cy)


def port_position(item, side, offset=0.5):
    fx, fy = port_factors(item, side, offset)
    x, y = item['x'] + fx*item['w'], item['y'] + fy*item['h']
    if item.get('rotation'):
        return rotate_point(x, y, item['rotation'], item['x'] + item['w']/2, item['y'] + item['h']/2)
    return x, y


def line_points(line):
    """Endpoints plus editable waypoints, or the single quadratic control point."""
    middle = [line['control']] if 'control' in line else line.get('via', ())
    return [(line['x1'], line['y1']), *middle, (line['x2'], line['y2'])]


def _item(raw, defaults, base_dir, theme):
    kind = raw.get('kind')
    if not isinstance(kind, str) or kind not in KINDS:
        raise ValueError(f'unknown kind {kind!r}; choose from {", ".join(sorted(KINDS))}')
    allowed = {'kind', 'id', 'text', 'role'} | STYLE | _EXTRA.get(kind, set())
    if kind in SHAPES:
        allowed.add('dashed')
    if kind == 'text' or kind in SHAPES:
        allowed.update(('runs', 'wrap'))
    if kind in BOXES:
        allowed |= {'x', 'y', 'w', 'h', 'rotation'}
    _fields(raw, allowed, kind)
    ident = _text(raw.get('id'), 'id')
    if not ident.strip() or any(c in ident for c in '\t\n'):
        raise ValueError('id must be a nonempty, single-line identifier')
    item = {'id': ident, 'kind': kind, **_style({**defaults, **raw}, kind, theme),
            'text': _text(raw.get('text', ''), 'text')}
    if 'wrap' in raw:
        item['text'] = wrap_text({**defaults, **raw}).get('text', '')
    if 'role' in raw:
        role = raw['role']
        if role not in ROLES:
            raise ValueError(f'role must be one of {", ".join(ROLES)}')
        if role == 'panel' and kind not in ('rect', 'roundRect'):
            raise ValueError('a panel must be a rect or roundRect')
        if role == 'junction' and kind not in SHAPES:
            raise ValueError('a junction must be a node shape')
        item['role'] = role
    if 'stack' in raw:
        item['stack'] = _text(raw['stack'], 'stack')
    if 'runs' in raw:
        item['runs'] = _text_runs(raw['runs'], item['italic'])
        label = ''.join(run['text'] for run in item['runs'])
        if 'text' in raw and item['text'] != label:
            raise ValueError('text must match the concatenated runs')
        item['text'] = label
    if item['text'] and kind in ('line', 'polyline', 'path', 'table', 'image'):
        raise ValueError(f'use a separate text object for a {kind} label')
    if kind in BOXES:
        item.update(x=_number(raw.get('x'), 'x'), y=_number(raw.get('y'), 'y'),
                    w=_size(raw.get('w'), 'w'), h=_size(raw.get('h'), 'h'))
        if 'rotation' in raw:
            item['rotation'] = _number(raw['rotation'], 'rotation') % 360
    if kind == 'roundRect' and 'radius' in raw:
        radius = _number(raw['radius'], 'radius')
        if not 0 <= radius <= min(item['w'], item['h'])/2:
            raise ValueError('radius must be between zero and half the shorter side')
        item['radius'] = radius
    if kind == 'path':
        ops = vector_path.commands(raw.get('d'))
        if item['fill'] != 'none' and not vector_path.closed(ops):
            raise ValueError('Close a filled path with Z')
        item['d'] = vector_path.serialize(ops)
    elif kind == 'line':
        if 'plotDataset' in raw:
            item['plotDataset'] = _text(raw['plotDataset'], 'plotDataset')
        if 'label' in raw:
            item.update({key: raw[key] for key in ('label', 'labelPosition', 'labelOffset') if key in raw})
        elif 'labelOffset' in raw or 'labelPosition' in raw:
            raise ValueError('labelOffset and labelPosition require a label')
        item['arrow'] = _bool(raw.get('arrow', False), 'arrow')
        if 'bus' in raw:
            item['bus'] = _text(raw['bus'], 'bus')
            if not item['bus'].strip():
                raise ValueError('bus must be a nonempty name')
        for end in ('from', 'to'):
            if end+'Offset' in raw:
                offset = _number(raw[end+'Offset'], end+'Offset')
                if not 0 < offset < 1 or end not in raw:
                    raise ValueError(f'{end}Offset requires a terminal and a fraction between 0 and 1')
                item[end+'Offset'] = offset
        if 'route' in raw:
            if raw['route'] != 'orthogonal' or 'via' in raw or 'control' in raw:
                raise ValueError('route must be orthogonal and cannot be combined with via or control')
            item['route'] = 'orthogonal'
        if 'via' in raw and 'control' in raw:
            raise ValueError('a line accepts either via waypoints or a quadratic control point')
        if 'via' in raw:
            item['via'] = [_point(p, 'via point') for p in _list(raw['via'], 'via')]
        if 'control' in raw:
            item['control'] = _point(raw['control'], 'control')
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
        if len(points) < (3 if closed else 2):
            raise ValueError('points needs at least two [x,y] pairs, or three for a closed polygon')
        item.update(points=[_point(p, 'point') for p in points],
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
        src = _text(raw.get('src'), 'src')
        if src.startswith(('data:image/png;base64,', 'data:image/jpeg;base64,')):
            data = b64decode(src.split(',', 1)[1], validate=True)
        else:
            path = base_dir / src
            data = path.read_bytes()
            item['src'] = path.resolve()
        if data.startswith(b'\x89PNG\r\n\x1a\n'):
            mime = 'image/png'
        elif data.startswith(b'\xff\xd8\xff'):
            mime = 'image/jpeg'
        else:
            raise ValueError('src must point to a PNG or JPEG image')
        item.update(data=data, mime=mime)
    if 'dashed' in raw:
        item['dashed'] = _bool(raw['dashed'], 'dashed')
    return item


def attach_ports(items, tolerance=0.5):
    # Index only cardinal ports. Ambiguous overlaps and near-misses remain coordinate-based.
    ports = {}

    def bucket(v):
        return math.floor(v / tolerance)

    for item in items:
        if item['kind'] not in SHAPES or (item.get('role') == 'panel' and is_guide(item)):
            continue
        for side in SIDES:
            px, py = port_position(item, side)
            ports.setdefault((bucket(px), bucket(py)), []).append((px, py, item['id'], side))
    for edge in items:
        if edge['kind'] != 'line':
            continue
        for key, suffix in (('from', '1'), ('to', '2')):
            if key in edge:
                continue
            x, y = edge['x' + suffix], edge['y' + suffix]
            bx, by = bucket(x), bucket(y)
            matches = [(ident, side) for dx in (-1, 0, 1) for dy in (-1, 0, 1)
                       for px, py, ident, side in ports.get((bx+dx, by+dy), ()) if math.hypot(x-px, y-py) <= tolerance]
            if len(matches) == 1:
                edge[key], edge[key + 'Side'] = matches[0]
                del edge['x' + suffix], edge['y' + suffix]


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
        toward = centers[1-index]
        if 'control' in line:
            toward = line['control']
        elif 'via' in line:
            toward = line['via'][0 if end == 'from' else -1]
        dx, dy = (other - own for own, other in zip(centers[index], toward))
        if abs(dx) * target['h'] >= abs(dy) * target['w']:
            auto = 'right' if dx >= 0 else 'left'
        else:
            auto = 'bottom' if dy >= 0 else 'top'
        side = line.setdefault(end + 'Side', auto)
        line[f'x{index+1}'], line[f'y{index+1}'] = port_position(target, side, line.get(end+'Offset', 0.5))


def _override(primitive, overrides):
    if overrides and primitive.get('id') in overrides:
        patch = overrides[primitive['id']]
        if not isinstance(patch, dict) or {'id', 'kind'} & patch.keys():
            raise ValueError('overrides must keep id and kind')
        primitive = {k: v for k, v in {**primitive, **patch}.items() if v is not None}
        for axis in 'xy':
            delta = 'd' + axis
            if delta in primitive:
                if axis not in primitive or axis in patch:
                    raise ValueError(f'{delta} requires a positioned item without an absolute {axis} override')
                primitive[axis] += _number(primitive.pop(delta), delta)
    return primitive


def normalize(scene, base_dir=None):
    _fields(scene, {'schemaVersion', 'width', 'height', 'items', 'background', 'defaults',
                    'snap', 'datasets', 'overrides', 'theme', 'palette'}, 'scene')
    validate_version(scene)
    theme = scene_theme(scene)
    fixed_canvas = 'width' in scene or 'height' in scene
    if fixed_canvas:
        width, height = (_size(scene.get(k), k) for k in ('width', 'height'))
    background = _color(theme.resolve_color(scene.get('background', '#FFFFFF')), 'background', False)
    defaults = scene.get('defaults', {})
    _fields(defaults, STYLE, 'defaults')
    base = Path(base_dir) if base_dir is not None else Path.cwd()
    sources = datasets(scene.get('datasets', {}))
    overrides = scene.get('overrides', {})
    if not isinstance(overrides, dict):
        raise ValueError('overrides must be keyed by expanded ID')
    sizing = Sizing(defaults, overrides, sources)
    objects, groups = {}, set()
    for index, raw in enumerate(root_items(scene)):
        if not isinstance(raw, dict):
            raise ValueError(f'items[{index}] must be an object')
        try:
            local_groups = set()
            for parents, primitive in expand(raw, theme, sizing):
                primitive = _override(primitive, overrides)
                primitive, link = materialize(primitive, sources)
                item = _item(primitive, defaults, base, theme)
                if link:
                    item['binding'] = link
                if parents:
                    if any(g in objects or g in groups for g in parents):
                        raise ValueError('a native group and another object share an id')
                    local_groups.update(parents)
                    item['groups'] = parents
                if item['id'] in objects or item['id'] in groups or item['id'] in local_groups:
                    raise ValueError(f'duplicate id {item["id"]!r}')
                objects[item['id']] = item
            groups.update(local_groups)
        except ValueError as exc:
            raise ValueError(f'items[{index}] ({raw.get("id", "?")}): {exc}') from exc
    if 'snap' in scene:
        attach_ports(objects.values(), _size(scene['snap'], 'snap'))
    lines = [item for item in objects.values() if item['kind'] == 'line']
    for line in lines:
        _endpoints(line, objects)
    if not fixed_canvas:
        width, height = canvas_size(objects.values())
    automatic = [line for line in lines if line.get('route')]
    if automatic:
        allocate_ports(automatic)
        obstacles = [obj for obj in objects.values() if obj['kind'] in BOXES]
        lanes = Lanes()
        for line in lines:
            if not line.get('route') and 'control' not in line:
                lanes.reserve(line, line_points(line))
        for line in automatic:
            _endpoints(line, objects)
            route(line, obstacles, width, height, lanes)
    labels = {}
    for line in lines:
        if 'label' not in line:
            continue
        raw_label = connector_label(line)
        del line['label']
        key = raw_label['id']
        if key in objects or key in groups:
            raise ValueError(f'duplicate label id {key!r}')
        label = _item(_override(raw_label, overrides), defaults, base, theme)
        if 'groups' in line:
            label['groups'] = line['groups']
        labels[key] = label
    unknown = overrides.keys() - objects.keys() - labels.keys()
    if unknown:
        raise ValueError(f'unknown override IDs: {sorted(unknown)}')
    # Keep each annotation next to its connector so native groups stay contiguous.
    items = list(objects.values())
    if labels:
        items = [part for item in items for part in (item, labels.get(item['id']+'-label')) if part]
    if not fixed_canvas and labels:
        width, height = canvas_size(items)
    return {'width': width, 'height': height, 'background': background, 'items': items}
