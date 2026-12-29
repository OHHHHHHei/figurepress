"""Measure effective labels and arrange mixed modules before resolving connectors."""

from dataclasses import dataclass, replace
from math import ceil

from data_bindings import materialize
from fields import _list, _number, _size, _text
from groups import bounds, translate, union
from text_checks import measure_label
from labels import wrap_text


@dataclass(frozen=True)
class Sizing:
    defaults: dict
    overrides: dict
    sources: dict
    prefix: str = ''

    def nested(self, prefix):
        return replace(self, prefix=self.prefix + prefix)

    def _patch(self, box):
        patch = self.overrides.get(self.prefix + _text(box.get('id'), 'id'), {})
        if not isinstance(patch, dict):
            raise ValueError('overrides must contain objects')
        return patch

    def dimensions(self, box):
        """A resized child changes the position of the siblings that follow it."""
        patch = self._patch(box)
        return {**box, **{k: _size(patch[k], k) for k in ('w', 'h') if k in patch}}

    def fit(self, box):
        """Measure edited and data-linked labels without baking the text into the source."""
        patch = self._patch(box)
        label = {k: v for k, v in {**box, **patch}.items() if v is not None}
        label, _ = materialize(label, self.sources)
        if not (label.get('text') or label.get('runs')):
            return box
        style = wrap_text({**self.defaults, **label})
        w, h = measure_label(style)
        size = style.get('fontSize', 16)
        if any(r.get('script') for r in label.get('runs', [])):
            h = max(h, size * 1.35)
        elif '\n' in style.get('text', ''):
            h = max(h, len(style['text'].split('\n')) * size * 1.2)
        # Rectangular text must fit inside the sloping or curved boundaries.
        if box.get('kind') == 'diamond':
            w, h = 2 * (w + 10), 2 * (h + 8)
        elif box.get('kind') == 'ellipse':
            w, h = max(w + 16, w * 1.32 + 12), max(h + 12, h * 1.32 + 10)
        elif box.get('kind') == 'text':
            w, h = w + 10, h + 4
        else:
            w, h = w + max(16, size * 1.1), h + max(12, size * 0.75)
        # A manual width or height override remains authoritative after layout too.
        if style.get('wrap'):
            w = style['w']
        return dict(box, w=patch.get('w', max(box.get('w', 0), ceil(w))),
                    h=patch.get('h', max(box.get('h', 0), ceil(h))))


def _frame(item):
    """Bound positioned geometry. Bound connectors follow their nodes after placement."""
    kind = item.get('kind')
    if kind == 'line':
        if 'from' in item or 'to' in item:
            return None
        for key in ('x1', 'y1', 'x2', 'y2'):
            _number(item.get(key), key)
    elif kind == 'polyline':
        _list(item.get('points'), 'points')
    elif kind != 'path':
        _text(kind, 'kind')
        for key in ('w', 'h'):
            _size(item.get(key), key)
        _number(item.get('rotation', 0), 'rotation')
    return bounds(item)


def _block(children, sizing):
    parts, frames = [], []
    for parents, child in children:
        item = translate(child, '', 0, 0)
        if item.get('kind') not in ('line', 'polyline', 'path'):
            item = sizing.dimensions(item)
            item.setdefault('x', 0)
            item.setdefault('y', 0)
            if 'w' not in item or 'h' not in item:
                for key in ('w', 'h'):
                    if key in item:
                        _size(item[key], key)
                item = sizing.fit(item)
        frame = _frame(item)
        if frame is not None:
            frames.append(frame)
        parts.append((parents, item))
    return parts, union(frames) if frames else None


def arrange(raw, children, sizing):
    """Each child occupies one slot, retaining its internal geometry and paint order."""
    if raw['layout'] not in ('row', 'column'):
        raise ValueError('group layout must be row or column')
    gap = _number(raw.get('gap', 24), 'gap')
    if gap < 0:
        raise ValueError('group gap must be nonnegative')
    align = _text(raw.get('align', 'center'), 'align')
    if align not in ('start', 'center', 'end'):
        raise ValueError('group align must be start, center or end')
    fraction = {'start': 0, 'center': 0.5, 'end': 1}[align]
    horizontal = raw['layout'] == 'row'
    blocks = [_block(block, sizing) for block in children]
    depth = 3 if horizontal else 2
    span = max((frame[depth] for _, frame in blocks if frame), default=0)
    cursor = 0
    for parts, frame in blocks:
        if frame is None:
            yield from parts
            continue
        cross = (span - frame[depth]) * fraction
        x, y = (cursor, cross) if horizontal else (cross, cursor)
        for parents, item in parts:
            yield parents, translate(item, '', x - frame[0], y - frame[1])
        cursor += frame[2 if horizontal else 3] + gap
