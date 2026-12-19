"""Retain editable freeform geometry while binding routed line ends for FigurePress edits."""

from html import escape
from math import hypot
from xml.etree import ElementTree as ET

from scene import SIDES, port_position
from xml_text import child, tag


_URI = 'urn:figurepress:route:1'


def extension(item, identifiers):
    attributes = ['auto="orthogonal"'] if item.get('route') else []
    if item.get('bus'):
        attributes.append(f'bus="{escape(item["bus"])}"')
    for key, end in (('from', 'source'), ('to', 'target')):
        if key+'Offset' in item:
            attributes.append(f'{end}Offset="{item[key+"Offset"]}"')
        if key in item:
            attributes.append(f'{end}="{identifiers[item[key]][0]}" {end}Side="{item[key+"Side"]}"')
    if not attributes:
        return ''
    return (f'<a:extLst><a:ext uri="{_URI}"><fp:route xmlns:fp="{_URI}" '
            f'{" ".join(attributes)}/></a:ext></a:extLst>')


def binding(el):
    extensions = child(el, 'spPr', 'extLst')
    if extensions is not None:
        for ext in extensions:
            if ext.get('uri') == _URI:
                return child(ext, 'route')
    return None


def read_path(el, box, *, include_polygons=False):
    """Read a single, open quadratic or polyline in parent coordinates."""
    if box.get('rotation') or box.get('flipH') or box.get('flipV') or not all(k in box for k in 'xywh'):
        return None
    paths = child(el, 'spPr', 'custGeom', 'pathLst')
    if paths is None or len(paths) != 1:
        return None
    path = paths[0]
    ops = [tag(op) for op in path]
    closed = include_polygons and ops[-1:] == ['close']
    if closed:
        ops.pop()
    curve = ops == ['moveTo', 'quadBezTo']
    if len(ops) == 2 and not curve and not include_polygons:
        meta = binding(el)
        if meta is None:
            return None
    if not curve and (len(ops) < 2 or ops[0] != 'moveTo' or set(ops[1:]) != {'lnTo'}):
        return None
    vertices = [point for op in path for point in op if tag(point) == 'pt']
    if len(vertices) != (3 if curve else len(ops)):
        return None
    try:
        sx = box['w'] / int(path.get('w', '0'))
        sy = box['h'] / int(path.get('h', '0'))
        points = [[box['x'] + int(pt.get('x'))*sx, box['y'] + int(pt.get('y'))*sy] for pt in vertices]
    except (TypeError, ValueError, ZeroDivisionError):
        return None  # Custom paths can contain guide formulas instead of explicit points.
    if closed:
        return dict(points=points, closed=True)
    return dict(sourcePoint=points[0], targetPoint=points[-1],
                **({'control': points[1]} if curve else {'via': points[1:-1]}))


def infer_bindings(shapes, boxes):
    """Opt in for legacy slides. Only unique, exact cardinal sites in the same group qualify."""
    ports = {}
    for key, box in boxes.items():
        el, parent, _ = shapes[key]
        preset = child(el, 'spPr', 'prstGeom')
        if preset is None or preset.get('prst') not in ('ellipse', 'rect', 'roundRect', 'diamond'):
            continue
        if not all(k in box for k in 'xywh') or box.get('rotation'):
            continue
        for side in SIDES:
            ports.setdefault(parent, []).append((*port_position(box, side), key, side))
    for key, (el, parent, _) in shapes.items():
        if tag(el) != 'sp' or binding(el) is not None:
            continue
        path = read_path(el, boxes[key])
        if not path:
            continue
        attributes = {}
        for end in ('source', 'target'):
            x, y = path[end+'Point']
            matches = [(i, side) for px, py, i, side in ports.get(parent, ()) if hypot(x-px, y-py) < 0.01]
            if len(matches) == 1:
                attributes[end], attributes[end+'Side'] = matches[0]
        if attributes:
            props = child(el, 'spPr')
            extensions = child(props, 'extLst')
            if extensions is None:
                extensions = ET.SubElement(props, 'a:extLst')
            ext = ET.SubElement(extensions, 'a:ext', uri=_URI)
            ET.SubElement(ext, 'fp:route', {'xmlns:fp': _URI, **attributes})


def move_path(el, path, ends):
    """Keep curve bulge and orthogonal end legs as the terminals move."""
    start, end = path['sourcePoint'], path['targetPoint']
    a, b = ends['source'], ends['target']
    shifts = [(a[i]-start[i], b[i]-end[i]) for i in (0, 1)]
    if 'control' in path:
        middle = [[v + (da+db)/2 for v, (da, db) in zip(path['control'], shifts)]]
    else:
        middle = [p[:] for p in path['via']]
        if not middle:
            return set_path(el, [a, b])
        for axis, (da, db) in enumerate(shifts):
            if abs(da-db) < 1e-6:
                for point in middle:
                    point[axis] += da
            else:
                if abs(start[axis]-middle[0][axis]) < 0.001:
                    middle[0][axis] = a[axis]
                if abs(end[axis]-middle[-1][axis]) < 0.001:
                    middle[-1][axis] = b[axis]
    set_path(el, [a, *middle, b])


def set_path(el, path, *, rebuild=False):
    points = [[round(v*9525) for v in p] for p in path]
    x, y = map(min, zip(*points))
    w, h = max(p[0] for p in points)-x, max(p[1] for p in points)-y
    native = child(el, 'spPr', 'custGeom', 'pathLst', 'path')
    native.attrib.update(w=str(max(w, 1)), h=str(max(h, 1)))
    if rebuild:
        native[:] = []
        for i in range(len(points)):
            op = ET.SubElement(native, 'a:lnTo' if i else 'a:moveTo')
            ET.SubElement(op, 'a:pt')
    vertices = [pt for op in native for pt in op if tag(pt) == 'pt']
    for pt, (px, py) in zip(vertices, points):
        pt.attrib.update(x=str(px-x), y=str(py-y))
    tr = child(el, 'spPr', 'xfrm')
    child(tr, 'off').attrib.update(x=str(x), y=str(y))
    child(tr, 'ext').attrib.update(cx=str(w), cy=str(h))
