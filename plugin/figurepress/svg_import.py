"""Import the editable primitives of a flat SVG diagram in document order."""

import math
from pathlib import Path
import re
import unicodedata
import xml.etree.ElementTree as ET

from scene import SIDES, port_position


SVG = 'http://www.w3.org/2000/svg'
SPACE = '{http://www.w3.org/XML/1998/namespace}space'
NUMBER = r'[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?'
PAINT = {'fill', 'stroke', 'stroke-width', 'font-size', 'font-family', 'font-weight', 'text-anchor', SPACE}
GEOMETRY = {
    'svg': {'version', 'width', 'height', 'viewBox', 'preserveAspectRatio'}, 'g': {'transform'},
    'rect': {'x', 'y', 'width', 'height', 'rx', 'ry'}, 'circle': {'cx', 'cy', 'r'},
    'ellipse': {'cx', 'cy', 'rx', 'ry'}, 'text': {'x', 'y'},
    'line': {'x1', 'y1', 'x2', 'y2', 'marker-end'}, 'polygon': {'points'},
    'polyline': {'points', 'marker-end'},
}
COLORS = {'black': '000000', 'white': 'FFFFFF', 'red': 'FF0000', 'green': '008000', 'blue': '0000FF',
          'gray': '808080', 'grey': '808080', 'silver': 'C0C0C0', 'navy': '000080', 'teal': '008080',
          'orange': 'FFA500', 'yellow': 'FFFF00', 'purple': '800080'}
META = {'title', 'desc', 'metadata'}


def _problem(detail):
    return ValueError(f'{detail}. Use flat SVG primitives with presentation attributes, or describe this region in the scene.')


def _tag(el):
    return el.tag.removeprefix('{' + SVG + '}')


def _check(el, keys):
    unknown = set(el.attrib) - keys - {'id'}
    if unknown:
        raise _problem(f'Unsupported {_tag(el)} attribute {sorted(unknown)[0]!r} (id={el.get("id", "")!r})')


def _length(value):
    m = re.fullmatch(f'({NUMBER})(px)?', str(value).strip())
    if m and math.isfinite(n := float(m[1])):
        return n
    raise _problem(f'Expected a finite SVG length in px or user units, got {value!r}')


def _numbers(value):
    return [_length(token) for token in re.split(r'[\s,]+', value.strip()) if token]


def _color(raw):
    color = raw.strip().lower()
    if color == 'none':
        return color
    if color in COLORS:
        return '#' + COLORS[color]
    if re.fullmatch(r'#[a-f0-9]{3}', color):
        return '#' + ''.join(c * 2 for c in color[1:]).upper()
    if re.fullmatch(r'#[a-f0-9]{6}', color):
        return color.upper()
    raise _problem(f'Unsupported SVG color {raw!r}. Use #RRGGBB for solid colors')


def _viewport(root):
    box = _numbers(root.attrib['viewBox']) if 'viewBox' in root.attrib else None
    if box is not None and (len(box) != 4 or min(box[2:]) <= 0):
        raise _problem('viewBox needs an origin and two positive extents')
    width = _length(root.get('width', box[2] if box else ''))
    height = _length(root.get('height', box[3] if box else ''))
    if min(width, height) <= 0:
        raise _problem('SVG width and height must be positive')
    left, top, bw, bh = box or (0, 0, width, height)
    aspect = root.get('preserveAspectRatio', 'xMidYMid meet').strip()
    if aspect not in ('xMidYMid', 'xMidYMid meet', 'none'):
        raise _problem(f'Unsupported preserveAspectRatio={aspect!r}')
    sx, sy = width / bw, height / bh
    if aspect == 'none' and not math.isclose(sx, sy):
        raise _problem('A nonuniform viewBox stretch would distort native text and strokes')
    scale = min(sx, sy)
    return width, height, scale, (width-bw*scale)/2 - left*scale, (height-bh*scale)/2 - top*scale


def _triangle(el):
    if _tag(el) == 'polygon':
        _check(el, {'points', 'fill', 'stroke'})
        pts = _numbers(el.get('points', ''))
    elif _tag(el) == 'path':
        _check(el, {'d', 'fill', 'stroke'})
        # One closed, absolute three-vertex path, as emitted by many diagram tools.
        p = rf'({NUMBER})[\s,]+({NUMBER})'
        m = re.fullmatch(rf'\s*M\s*{p}[\s,]*(?:L\s*)?{p}[\s,]*(?:L\s*)?{p}\s*[zZ]\s*', el.get('d', ''))
        pts = list(map(float, m.groups())) if m else []
    else:
        pts = []
    if len(pts) != 6:
        raise _problem('SVG arrow marker requires a closed, three-vertex triangular head')
    points = sorted(zip(pts[::2], pts[1::2]))
    base1, base2, tip = points
    if not (math.isclose(base1[0], base2[0]) and tip[0] > base1[0] and base1[1] < base2[1]
            and math.isclose((base1[1]+base2[1])/2, tip[1], abs_tol=1e-6)):
        raise _problem('SVG arrow marker must point right in its local coordinates')
    return tip


def _arrow(value, markers, stroke):
    if value in ('', 'none'):
        return False
    ref = re.fullmatch(r'url\(#([^\s)]+)\)', value)
    marker = markers.get(ref[1]) if ref else None
    if marker is None:
        raise _problem(f'Unknown SVG marker-end {value!r}')
    _check(marker, {'viewBox', 'refX', 'refY', 'orient', 'markerWidth', 'markerHeight', 'markerUnits', 'fill', 'stroke'})
    if (marker.get('orient') not in ('auto', 'auto-start-reverse') or marker.get('markerUnits', 'strokeWidth') != 'strokeWidth'
            or len(marker) != 1):
        raise _problem('Only a single, direction-following, stroke-scaled arrowhead is supported')
    tip = _triangle(marker[0])
    view = _numbers(marker.get('viewBox', ''))
    if view and (len(view) != 4 or min(view[2:]) <= 0):
        raise _problem('Arrow marker viewBox requires four numbers with positive extents')
    if (min(_length(marker.get('markerWidth', 3)), _length(marker.get('markerHeight', 3))) <= 0
            or not all(math.isclose(_length(marker.get(k, 0)), n, abs_tol=1e-6)
                       for k, n in zip(('refX', 'refY'), tip))):
        raise _problem('Arrow marker must have a positive size and use its tip as reference point')
    paint = marker[0].get('fill', marker.get('fill', 'black'))
    border = marker[0].get('stroke', marker.get('stroke', 'none'))
    if (paint != 'context-stroke' and _color(paint) != stroke) or _color(border) != 'none':
        raise _problem('Use a solid arrowhead matching the line stroke')
    return True


def _plain_text(value, style):
    if style.get(SPACE) == 'preserve':
        return value.replace('\t', ' ').replace('\n', ' ')
    return ' '.join(value.split())


def _text_items(el, style, scale, ox, oy):
    if _color(style.get('stroke', 'none')) != 'none':
        raise _problem('Outlined text requires a separate editable approximation')
    color = _color(style.get('fill', 'black'))
    if color == 'none':
        return []
    weight = style.get('font-weight', 'normal')
    if weight not in ('normal', 'bold', '400', '700'):
        raise _problem(f'Unsupported font-weight {weight!r}. Use normal or bold')
    anchor = style.get('text-anchor', 'start')
    if anchor not in ('start', 'middle', 'end'):
        raise _problem(f'Unsupported text-anchor {anchor!r}')
    align = {'start': 'left', 'middle': 'center', 'end': 'right'}[anchor]
    size = scale * _length(style.get('font-size', 16))
    if size <= 0:
        raise _problem('SVG font-size must be positive')
    family = style.get('font-family', 'Times New Roman').split(',', 1)[0].strip(' "\'')
    generic = {'sans-serif': 'Arial', 'serif': 'Times New Roman', 'monospace': 'Courier New'}
    font = generic.get(family, family)
    if not len(el):
        lines = [(el, el.get('x', 0), el.get('y', 0))]
    else:
        if (el.text or '').strip():
            raise _problem('Mixed text before positioned tspan labels')
        lines = []
        for span in el:
            _check(span, {'x', 'y'})
            if (_tag(span) != 'tspan' or len(span) or (span.tail or '').strip()
                    or 'x' not in span.attrib or 'y' not in span.attrib):
                raise _problem('Use text or separate tspan elements with explicit x and y')
            lines.append((span, span.get('x'), span.get('y')))
    result = []
    for child, x, y in lines:
        text = _plain_text(child.text or '', style)
        if not text:
            continue
        x, baseline = _length(x)*scale + ox, _length(y)*scale + oy
        # SVG anchors set positions independently of the advance width. Size the text box generously,
        # then invert our exporters' anchor/padding/baseline mapping to preserve each anchor exactly.
        ems = sum(1.0 if unicodedata.east_asian_width(c) in 'WF' else 0.65 for c in text)
        width = max(size, ems*size + 8)
        left = {'start': x-4, 'middle': x-width/2, 'end': x-width+4}[anchor]
        result.append(dict(kind='text', x=left, y=baseline-size*0.94, w=width, h=size*1.2,
                           fill='none', stroke='none', text=text, textColor=color, fontSize=size,
                           fontFamily=font, bold=weight in ('bold', '700'), align=align))
    return result


def _attach(items):
    # Index only cardinal ports. Ambiguous overlaps and near-misses remain coordinate-based.
    ports = {}
    for item in items:
        if item['kind'] not in ('rect', 'roundRect', 'ellipse', 'diamond'):
            continue
        for side in SIDES:
            px, py = port_position(item, side)
            ports.setdefault((math.floor(px), math.floor(py)), []).append((px, py, item['id'], side))
    for edge in items:
        if edge['kind'] != 'line':
            continue
        for key, x, y in (('from', edge['x1'], edge['y1']), ('to', edge['x2'], edge['y2'])):
            bx, by = math.floor(x), math.floor(y)
            matches = [(ident, side) for dx in (-1, 0, 1) for dy in (-1, 0, 1)
                       for px, py, ident, side in ports.get((bx+dx, by+dy), ()) if math.hypot(x-px, y-py) <= 0.5]
            if len(matches) == 1:
                edge[key], edge[key + 'Side'] = matches[0]
                suffix = '1' if key == 'from' else '2'
                del edge['x' + suffix], edge['y' + suffix]


def _diamond(points):
    if len(points) != 4:
        return None
    xs, ys = zip(*points)
    x, y, w, h = min(xs), min(ys), max(xs)-min(xs), max(ys)-min(ys)
    if min(w, h) <= 0:
        return None
    expected = [(x+w/2, y), (x+w, y+h/2), (x+w/2, y+h), (x, y+h/2)]
    sides = []
    for px, py in points:
        match = next((i for i, (ex, ey) in enumerate(expected) if math.hypot(px-ex, py-ey) < 1e-6), None)
        if match is None:
            return None
        sides.append(match)
    turns = {(sides[(i+1) % 4] - s) % 4 for i, s in enumerate(sides)}
    if turns == {1} or turns == {3}:
        return dict(kind='diamond', x=x, y=y, w=w, h=h)
    return None


def scene_from_svg(path) -> dict:
    """Read a local SVG and return a raw scene accepted by FigurePress normalization."""
    data = Path(path).read_bytes()
    if b'<?xml-stylesheet' in data:
        raise _problem('Expand external SVG stylesheets to presentation attributes first')
    try:
        root = ET.fromstring(data)
    except ET.ParseError as error:
        raise ValueError(f'Invalid SVG XML: {error}') from error
    if _tag(root) != 'svg':
        raise _problem('Expected an SVG root element')
    width, height, scale, ox, oy = _viewport(root)
    markers, explicit = {}, set()
    for el in root.iter():
        if 'id' in el.attrib:
            ident = el.get('id')
            if ident in explicit:
                raise _problem(f'Duplicate SVG id {ident!r}')
            explicit.add(ident)
            if _tag(el) == 'marker':
                markers[ident] = el
    items = []
    used = set()

    def emit(item, template):
        ident = template
        n = len(items) + 1
        if not ident or ident in used:
            while (ident := f'svg-{n}') in used or ident in explicit:
                n += 1
        item['id'] = ident
        used.add(ident)
        items.append(item)

    def walk(el, inherited, dx, dy):
        tag = _tag(el)
        if tag in META:
            return
        if tag == 'defs':
            # A stylesheet affects the visible tree even when placed inside <defs>.
            if any(_tag(child) == 'style' for child in el.iter()):
                raise _problem('Expand SVG CSS rules to presentation attributes first')
            return
        if tag not in GEOMETRY or (tag == 'svg' and el is not root):
            raise _problem(f'Unsupported SVG element <{tag}> (id={el.get("id", "")!r})')
        _check(el, PAINT | GEOMETRY[tag])
        style = {**inherited, **{k: v for k, v in el.attrib.items() if k in PAINT}}
        if tag in ('svg', 'g'):
            if transform := el.get('transform'):
                m = re.fullmatch(r'\s*translate\(([^()]*)\)\s*', transform)
                values = _numbers(m[1]) if m else []
                if len(values) not in (1, 2):
                    raise _problem(f'Unsupported SVG transform {transform!r}. Flatten transforms to coordinates')
                dx += values[0] * scale
                dy += values[1] * scale if len(values) == 2 else 0
            for child in el:
                walk(child, style, dx, dy)
            return
        if tag == 'text':
            for label in _text_items(el, style, scale, dx, dy):
                emit(label, el.get('id'))
            return
        if any(_tag(child) not in META for child in el):
            raise _problem(f'Unsupported nested content in <{tag}>')
        stroke = _color(style.get('stroke', 'none'))
        paint = dict(fill=_color(style.get('fill', 'black')), stroke=stroke,
                     strokeWidth=scale*_length(style.get('stroke-width', 1)))

        def length(key):
            return _length(el.get(key, 0)) * scale

        if tag == 'rect':
            w, h, rx, ry = length('width'), length('height'), length('rx'), length('ry')
            rounded = bool((rx or ry) and not ('rx' in el.attrib and rx == 0) and not ('ry' in el.attrib and ry == 0))
            item = dict(kind='roundRect' if rounded else 'rect', x=length('x')+dx, y=length('y')+dy, w=w, h=h)
        elif tag in ('ellipse', 'circle'):
            rx = length('r' if tag == 'circle' else 'rx')
            ry = length('r' if tag == 'circle' else 'ry')
            item = dict(kind='ellipse', x=length('cx')+dx-rx, y=length('cy')+dy-ry, w=rx*2, h=ry*2)
        elif tag == 'line':
            item = dict(kind='line', x1=length('x1')+dx, y1=length('y1')+dy,
                        x2=length('x2')+dx, y2=length('y2')+dy, arrow=_arrow(el.get('marker-end', ''), markers, stroke))
        else:
            values = _numbers(el.get('points', ''))
            if len(values) < (6 if tag == 'polygon' else 4) or len(values) % 2:
                raise _problem(f'Invalid <{tag}> points list')
            if tag == 'polyline' and paint['fill'] != 'none' and len(values) > 4:
                raise _problem('Open SVG polylines with fill must be separated into a polygon and line')
            points = [[x*scale+dx, y*scale+dy] for x, y in zip(values[::2], values[1::2])]
            if tag == 'polygon':
                item = _diamond(points) or dict(kind='polyline', points=points, closed=True, arrow=False)
            else:
                item = dict(kind='polyline', points=points, closed=False,
                            arrow=_arrow(el.get('marker-end', ''), markers, stroke))
        if 'w' in item and (item['w'] == 0 or item['h'] == 0):
            return
        emit({**item, **paint}, el.get('id'))

    walk(root, {}, ox, oy)
    _attach(items)
    return dict(width=width, height=height, background='#FFFFFF', items=items)
