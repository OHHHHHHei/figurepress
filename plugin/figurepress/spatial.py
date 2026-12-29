"""Page bounds and spatial indexing for rendering and layout checks."""

from bisect import bisect_left, bisect_right

from groups import bounds
from vector_path import visible_bounds


def rect(obj, inset=0):
    x, y, w, h = bounds(obj)
    return x+inset, y+inset, x+w-inset, y+h-inset


def _quadratic_span(start, control, end):
    """Find the visible extent along one axis, excluding the control handle."""
    low, high = sorted((start, end))
    denominator = start - 2*control + end
    if denominator:
        t = (start - control) / denominator
        if 0 < t < 1:
            point = (1-t)**2 * start + 2*t*(1-t) * control + t*t * end
            low, high = min(low, point), max(high, point)
    return low, high


def outside_canvas(view):
    """Return IDs in drawing order, allowing native formats 0.01 px of rounding."""
    outside = []
    for item in view['items']:
        if item['kind'] == 'path':
            left, top, right, bottom = visible_bounds(item['d'])
        elif item['kind'] == 'line' and 'control' in item:
            cx, cy = item['control']
            left, right = _quadratic_span(item['x1'], cx, item['x2'])
            top, bottom = _quadratic_span(item['y1'], cy, item['y2'])
        else:
            left, top, right, bottom = rect(item)
        if left < -0.01 or top < -0.01 or right > view['width'] + 0.01 or bottom > view['height'] + 0.01:
            outside.append(item['id'])
    return outside


class BoxIndex:
    def __init__(self, boxes):
        self.objects = list(boxes)
        self.rects = [rect(obj) for obj in self.objects]
        self.axes = []
        for axis in (0, 1):
            starts = sorted((r[axis], i) for i, r in enumerate(self.rects))
            span = max((r[axis+2]-r[axis] for r in self.rects), default=0)
            self.axes.append(([v for v, i in starts], [i for v, i in starts], span))

    def _candidates(self, area, after=-1):
        # Search the axis with fewer candidates. Edges can have zero width or height.
        slices = []
        for axis, (starts, order, span) in enumerate(self.axes):
            low = bisect_right(starts, area[axis]-span)
            high = bisect_left(starts, area[axis+2])
            slices.append((high-low, axis, low, high))
        _, axis, low, high = min(slices)
        x, y, right, bottom = area
        for i in sorted(self.axes[axis][1][low:high]):
            if i <= after:
                continue
            l, t, r, b = self.rects[i]
            if l < right and t < bottom and r > x and b > y:
                yield i

    def pairs(self):
        for i, area in enumerate(self.rects):
            for j in self._candidates(area, i):
                yield self.objects[i], self.objects[j], area, self.rects[j]

    def near(self, edge):
        for i in self._candidates(rect(edge)):
            yield self.objects[i]
