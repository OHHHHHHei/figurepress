"""Shared orthogonal segment index for routing and layout diagnostics."""

from collections import defaultdict
from math import hypot


def _intervals(points):
    for a, b in zip(points, points[1:]):
        for axis in (0, 1):
            if abs(a[axis]-b[axis]) < 0.001:
                lo, hi = sorted((a[1-axis], b[1-axis]))
                if hi-lo > 1:
                    yield (axis, round(a[axis], 3)), lo, hi
                break
        else:
            dx, dy = b[0]-a[0], b[1]-a[1]
            length = hypot(dx, dy)
            if length <= 1:
                continue
            # Project a diagonal onto a canonical direction so reversed segments match.
            ux, uy = (dx/length, dy/length) if dx > 0 else (-dx/length, -dy/length)
            normal = round(ux*a[1]-uy*a[0], 3)
            lo, hi = sorted(ux*p[0]+uy*p[1] for p in (a, b))
            yield (round(ux, 6), round(uy, 6), normal), lo, hi


class Lanes:
    def __init__(self):
        self.segments = defaultdict(list)

    def reserve(self, line, path):
        for key, start, end in _intervals(path):
            self.segments[key].append((start, end, line))

    def conflicts(self, line, path):
        for key, start, end in _intervals(path):
            for a, b, other in self.segments.get(key, ()):
                if other['id'] == line['id'] or (line.get('bus') and line['bus'] == other.get('bus')):
                    continue
                length = min(b, end) - max(a, start)
                if length > 1:
                    yield other, length

    def cost(self, line, path):
        return sum(length for _, length in self.conflicts(line, path))


def allocate_ports(lines):
    """Order connections on each side by the opposite endpoint, keeping buses together."""
    sides = defaultdict(list)
    for line in lines:
        for end, other in [('from', '2'), ('to', '1')]:
            if end in line and end+'Offset' not in line:
                side = line[end+'Side']
                axis = 'y' if side in ('left', 'right') else 'x'
                sides[line[end], side].append((line[axis+other], line, end))
    for endpoints in sides.values():
        groups = {}
        for _, line, end in sorted(endpoints, key=lambda item: item[0]):
            group = ('bus', line['bus']) if line.get('bus') else ('edge', line['id'], end)
            groups.setdefault(group, []).append((line, end))
        if len(groups) > 1:
            for i, group in enumerate(groups.values(), 1):
                for line, end in group:
                    line[end+'Offset'] = i/(len(groups)+1)
