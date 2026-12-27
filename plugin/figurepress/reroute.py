"""Recompute affected automatic routes in page coordinates after a native edit."""

from math import dist

from fields import is_guide
from groups import bounds
from lanes import Lanes
from routing import crosses, route
from scene import line_points, port_position


def _nodes(view):
    boxes = {}
    for obj in view['items']:
        if obj['kind'] in ('line', 'group', 'freeform') or 'w' not in obj:
            continue
        x, y, w, h = bounds(obj)
        kind = 'diamond' if obj['kind'] == 'rhombus' else obj['kind']
        # Compare routing geometry only. An ordinary label edit leaves all lanes intact.
        boxes[obj['id']] = dict(id=obj['id'], kind=kind, x=x, y=y, w=w, h=h,
                                role=obj.get('role') if is_guide(obj) else None)
    return boxes


def _near(path, box):
    # Include the router's six-pixel clearance so a removed obstacle can release a detour.
    pad = 6.01
    x, y, w, h = (box[k] for k in 'xywh')
    rect = x-pad, y-pad, x+w+pad, y+h+pad
    return any(crosses(a, b, rect) for a, b in zip(path, path[1:]))


def changed_paths(before, after):
    """Yield only modified paths, converted back to the parent group's coordinates."""
    old, boxes = _nodes(before), _nodes(after)
    moved = [i for i in boxes if boxes[i] != old.get(i)]
    previous = {e['id']: e for e in before['items'] if e.get('route')}
    lanes, pending = Lanes(), []
    for edge in after['items']:
        if edge['kind'] != 'line' or 'control' in edge:
            continue
        if edge.get('route') != 'orthogonal':
            lanes.reserve(edge, line_points(edge))
            continue
        original = previous.get(edge['id'])
        path = line_points(edge)
        if original and line_points(original) == path and all(
                edge.get(k) == original.get(k) and edge.get(k) not in moved for k in ('from', 'to')):
            if not any(_near(path, boxes[i]) or (i in old and _near(path, old[i])) for i in moved):
                lanes.reserve(edge, path)
                continue
        pending.append((edge, path))
    for edge, path in pending:
        line = edge.copy()
        line.pop('via', None)
        for key, n in [('from', '1'), ('to', '2')]:
            node = boxes.get(line.get(key))
            if node and line.get(key+'Side'):
                line['x'+n], line['y'+n] = port_position(node, line[key+'Side'], line.get(key+'Offset', 0.5))
        route(line, boxes.values(), after['width'], after['height'], lanes)
        points = line_points(line)
        if len(points) != len(path) or any(dist(a, b) > 0.001 for a, b in zip(path, points)):
            yield edge['id'], [edge['frame'].local(p) for p in points]
