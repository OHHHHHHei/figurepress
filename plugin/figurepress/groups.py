"""Convert contiguous native groups into parent-local geometry for both document writers."""

from dataclasses import dataclass
from itertools import groupby
from math import cos, radians, sin

import vector_path
from fields import _list, _number, _point, _text


@dataclass(frozen=True)
class Frame:
    x: float = 0
    y: float = 0
    sx: float = 1
    sy: float = 1

    def point(self, point):
        x, y = point
        return self.x + x*self.sx, self.y + y*self.sy

    def local(self, point):
        return [(point[0]-self.x)/self.sx, (point[1]-self.y)/self.sy]

    def box(self, geo):
        x, y = self.point((geo['x'], geo['y']))
        return dict(x=x, y=y, w=self.sx*geo['w'], h=self.sy*geo['h'])

    def nested(self, geo, offset=(0, 0), extent=(0, 0)):
        x, y = self.point((geo['x'], geo['y']))
        sx = self.sx * (geo['w']/extent[0] if extent[0] else 1)
        sy = self.sy * (geo['h']/extent[1] if extent[1] else 1)
        return Frame(x-offset[0]*sx, y-offset[1]*sy, sx, sy)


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

    if item.get('kind') == 'path':
        item['d'] = vector_path.transform(item.get('d'), dx, dy)
    for key in ('points', 'via'):
        if key in item:
            item[key] = [move(p) for p in _list(item[key], key)]
    if 'control' in item:
        item['control'] = move(item['control'])
    return item


def bounds(item):
    """Return the shape frame or the bounding box of an editable path, including handles."""
    if item.get('kind') == 'path':
        points = vector_path.vertices(item['d'])
    elif 'points' in item:
        points = item['points']
    elif item['kind'] == 'line':
        points = [(item['x1'], item['y1']), (item['x2'], item['y2']), *item.get('via', [])]
        if 'control' in item:
            points.append(item['control'])
    else:
        x, y, w, h = (item[k] for k in 'xywh')
        if item.get('rotation'):
            angle = radians(item['rotation'])
            c, s = abs(cos(angle)), abs(sin(angle))
            rw, rh = w*c + h*s, w*s + h*c
            return x+(w-rw)/2, y+(h-rh)/2, rw, rh
        return x, y, w, h
    xs, ys = zip(*points)
    return min(xs), min(ys), max(xs)-min(xs), max(ys)-min(ys)


def union(frames):
    frames = list(frames)
    x = min(b[0] for b in frames)
    y = min(b[1] for b in frames)
    return x, y, max(b[0]+b[2] for b in frames)-x, max(b[1]+b[3] for b in frames)-y


def tree(items, depth=0):
    """Preserve paint order. Only native groups add a level to the flat layout."""
    def parent(item):
        path = item.get('groups', ())
        return path[depth] if depth < len(path) else None

    for name, members in groupby(items, parent):
        if name is None:
            yield from members
            continue
        members = list(members)
        x, y, w, h = union(bounds(item) for item in members)
        local = [translate(item, '', -x, -y) for item in members]
        yield dict(id=name, kind='group', x=x, y=y, w=max(w, 1), h=max(h, 1),
                   children=list(tree(local, depth+1)))
