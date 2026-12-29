"""Check the visible text of a resolved scene or document against supplied evidence."""

import re

from fields import _list, _text
from spatial import BoxIndex
from vector_path import commands
from text_checks import table_cells


def required_phrases(values):
    if values is None:
        return ()
    phrases = [_text(v, 'required_text entry').strip() for v in _list(values, 'required_text')]
    if not all(phrases):
        raise ValueError('required_text entries cannot be blank')
    return tuple(dict.fromkeys(phrases))


def label_expectations(values):
    if values is None:
        return {}
    if not isinstance(values, dict) or not values:
        raise ValueError('expected_labels must map object IDs to labels')
    for ident, label in values.items():
        if not _text(ident, 'object ID').strip() or not _text(label, 'expected label').strip():
            raise ValueError('expected_labels IDs and labels cannot be blank')
    return values


def check_labels(items, expected, report):
    """Check the assignment as well as the value. IDs are local to the supplied view."""
    by_id = {item['id']: item for item in items}
    for ident, label in expected.items():
        item = by_id.get(ident, {})
        actual = item.get('text') or item.get('label')
        if not actual or _phrase(actual) != _phrase(label):
            report('label_mismatch', [{'id': ident}], 'Check the source value and object ID.',
                   expected=label, actual=actual)


def _labels(items):
    for item in items:
        if item['kind'] == 'table':
            yield from (cell['text'] for cell in table_cells(item))
        else:
            yield item.get('text') or item.get('label') or ''
            yield from item.get('labels', [])


def _phrase(text):
    # A soft wrap inside a CJK phrase doesn't introduce a word boundary.
    cjk = r'[\u3000-\u9fff]'
    joined = re.sub(rf'(?<={cjk})\n|\n(?={cjk})', '', text)
    return ' '.join(joined.split())


def check_phrases(items, phrases, report):
    """Match within one label. Preserve case, mathematical operators and numeric boundaries."""
    labels = [_phrase(s) for s in _labels(items) if s]
    for phrase in phrases:
        value = _phrase(phrase)
        pattern = re.escape(value)
        if value[0].isascii() and value[0].isalnum():
            pattern = r'(?<!\w)' + pattern
        if value[0].isdigit():
            pattern = r'(?<!\d\.)' + pattern
        if value[-1].isascii() and value[-1].isalnum():
            pattern += r'(?!\w)'
        if value[-1].isdigit():
            pattern += r'(?!\.\d)'
        if not any(re.search(pattern, label) for label in labels):
            report('missing_text', [], 'Check the required wording against the source.', expected=phrase)


def _luminance(color):
    if not isinstance(color, str) or not re.fullmatch('#[0-9a-fA-F]{6}', color):
        return None
    channels = (int(color[i:i+2], 16) / 255 for i in (1, 3, 5))
    linear = (x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in channels)
    return sum(a * b for a, b in zip(linear, (0.2126, 0.7152, 0.0722)))


def _outline(layer):
    """Yield the segments of a filled outline for center-point sampling."""
    if layer['kind'] == 'polyline':
        points = layer['points']
        yield from zip(points, points[1:] + points[:1])
        return
    for op, points in commands(layer['d']):
        if op == 'M':
            previous = start = points[0]
        elif op == 'Z':
            yield previous, start
            previous = start
        elif op == 'L':
            yield previous, points[0]
            previous = points[0]
        else:
            control = (previous, *points)
            for i in range(1, 25):
                row, t = control, i / 24
                while len(row) > 1:
                    row = [((1-t)*x + t*u, (1-t)*y + t*v) for (x, y), (u, v) in zip(row, row[1:])]
                yield previous, row[0]
                previous = row[0]


def _covers(layer, x, y):
    if layer.get('outline'):
        layer = layer['outline']
    if 'w' in layer:
        return layer['x'] <= x < layer['x']+layer['w'] and layer['y'] <= y < layer['y']+layer['h']
    winding = 0
    for (a, b), (c, d) in _outline(layer):
        if min(b, d) <= y < max(b, d) and x < a + (y-b)*(c-a)/(d-b):
            winding += 1 if d > b else -1
    return winding != 0


def check_contrast(view, report):
    """Use solid fills in paint order. Skip image and unknown native backgrounds."""
    items = view['items']
    order = {id(obj): index for index, obj in enumerate(items)}
    layers = BoxIndex(i for i in items if i['kind'] != 'group'
                      and ('w' in i or i['kind'] == 'path' or i.get('closed'))
                      and (i.get('fill') not in (None, 'none') or i['kind'] == 'image'))
    for obj in items:
        if not obj.get('text') or 'w' not in obj:
            continue
        ink = _luminance(obj.get('textColor'))
        if ink is None:
            continue
        background = obj.get('fill')
        if background in (None, 'none'):
            background = view.get('background')
            cx, cy = obj['x'] + obj['w']/2, obj['y'] + obj['h']/2
            for layer in layers.near(obj):
                if order[id(layer)] >= order[id(obj)]:
                    break
                if _covers(layer, cx, cy):
                    known = layer['kind'] != 'image' and layer.get('outline', True) is not None
                    background = layer.get('fill') if known else None
        paper = _luminance(background)
        if paper is not None:
            ratio = (max(ink, paper) + 0.05) / (min(ink, paper) + 0.05)
            if ratio < 3:
                report('low_contrast', [obj], 'Increase text contrast against its background.',
                       ratio=round(ratio, 2), foreground=obj['textColor'], background=background)
