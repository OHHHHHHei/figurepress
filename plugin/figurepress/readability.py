"""Check the visible text of a resolved scene or document against supplied evidence."""

import re

from fields import _list, _text
from spatial import BoxIndex
from text_checks import table_cells


def required_phrases(values):
    if values is None:
        return ()
    phrases = [_text(v, 'required_text entry').strip() for v in _list(values, 'required_text')]
    if not all(phrases):
        raise ValueError('required_text entries cannot be blank')
    return tuple(dict.fromkeys(phrases))


def _labels(items):
    for item in items:
        if item['kind'] == 'table':
            yield from (cell['text'] for cell in table_cells(item))
        else:
            yield item.get('text') or item.get('label') or ''
            yield from item.get('labels', [])


def check_phrases(items, phrases, report):
    """Match within one label. Preserve case, mathematical operators and numeric boundaries."""
    labels = [' '.join(s.split()) for s in _labels(items) if s]
    for phrase in phrases:
        value = ' '.join(phrase.split())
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


def check_contrast(view, report):
    """Use solid fills in paint order. Skip image and unknown native backgrounds."""
    items = view['items']
    order = {id(obj): index for index, obj in enumerate(items)}
    layers = BoxIndex(i for i in items if 'w' in i and i['kind'] != 'group'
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
                if layer['x'] <= cx < layer['x']+layer['w'] and layer['y'] <= cy < layer['y']+layer['h']:
                    background = layer.get('fill') if layer['kind'] != 'image' else None
        paper = _luminance(background)
        if paper is not None:
            ratio = (max(ink, paper) + 0.05) / (min(ink, paper) + 0.05)
            if ratio < 3:
                report('low_contrast', [obj], 'Increase text contrast against its background.',
                       ratio=round(ratio, 2), foreground=obj['textColor'], background=background)
