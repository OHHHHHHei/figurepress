"""Page-space broad phase for overlap and connector checks, in document order."""

from bisect import bisect_left, bisect_right

from groups import bounds


def rect(obj, inset=0):
    x, y, w, h = bounds(obj)
    return x+inset, y+inset, x+w-inset, y+h-inset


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
