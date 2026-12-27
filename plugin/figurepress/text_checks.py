"""Font discovery, text metrics and area checks for labels and table cells."""

from functools import lru_cache
import math
import os
import shutil
import subprocess
import unicodedata

from fields import SCRIPT_SCALE, _bool, _size, _text, _text_runs


@lru_cache(maxsize=1)
def installed_fonts():
    tool = shutil.which('fc-list')
    if not tool and os.name == 'posix':
        # Desktop clients often omit Homebrew from PATH. Use the same font
        # metrics for files opened from the app and from a terminal.
        tool = shutil.which('fc-list', path='/opt/homebrew/bin:/usr/local/bin:/usr/bin')
    if not tool:
        return {}
    result = subprocess.run([tool, '-f', r'%{family}\t%{file}\t%{style}\n'], capture_output=True, text=True)
    fonts = {}
    for row in result.stdout.splitlines():
        parts = row.split('\t')
        if len(parts) != 3:
            continue
        family, path, style = parts
        for key in family.casefold().split(','):
            if key not in fonts or style.lower().startswith(('regular', 'normal', 'book')):
                fonts[key] = path
    return fonts


@lru_cache(maxsize=128)
def _font(path):
    try:
        from PIL import ImageFont
        return ImageFont.truetype(path, 100)
    except (ImportError, OSError):
        return None


def _text_width(text, size, font):
    if not (font and hasattr(font, 'getlength')):
        return size * sum(1 if unicodedata.east_asian_width(c) in 'WF' else 0.55 for c in text)
    if not any(unicodedata.east_asian_width(c) in 'WF' for c in text):
        return font.getlength(text) * size / 100
    # Latin fonts (such as Arial) measure CJK chars as narrow .notdef boxes; keep full-width advance.
    total, chunk = 0.0, []
    for char in text:
        if unicodedata.east_asian_width(char) in 'WF':
            if chunk:
                total += font.getlength(''.join(chunk)) * size / 100
                chunk.clear()
            total += max(font.getlength(char) * size / 100, size)
        else:
            chunk.append(char)
    if chunk:
        total += font.getlength(''.join(chunk)) * size / 100
    return total


def _measure(obj, path):
    size = obj['fontSize']
    font = _font(path) if path else None
    runs = obj.get('runs')
    if runs:
        w = sum(_text_width(r['text'], size, font) * (SCRIPT_SCALE if r.get('script') else 1) for r in runs)
        lines = 1
    else:
        parts = obj.get('text', '').split('\n')
        w = max((_text_width(line, size, font) for line in parts), default=0.0)
        lines = len(parts)
    return w * (1.04 if obj.get('bold') else 1), lines * size * 1.12


def measure_label(obj):
    """Use the same metrics before placement as the final text overflow check."""
    family = _text(obj.get('fontFamily', 'Arial'), 'fontFamily')
    probe = dict(fontSize=_size(obj.get('fontSize', 16), 'fontSize'),
                 bold=_bool(obj.get('bold', False), 'bold'),
                 text=_text(obj.get('text', ''), 'text'))
    if 'runs' in obj:
        probe['runs'] = _text_runs(obj['runs'], False)
    return _measure(probe, installed_fonts().get(family.casefold()))


def _ink_box(obj, width, height):
    # Text frames include generous authoring margins. Only compare their visible label area.
    width, height = min(width, obj['w']), min(height*0.84, obj['h'])
    factor = {'left': 0, 'center': 0.5, 'right': 1}.get(obj.get('align'), 0.5)
    x = obj['x'] + (obj['w']-width)*factor
    return dict(obj, x=x, y=obj['y']+(obj['h']-height)/2, w=width, h=height)


def table_cells(table):
    if 'cells' in table:
        yield from table['cells']
        return
    rows = table['rows']
    for r, row in enumerate(rows, 1):
        for c, text in enumerate(row, 1):
            yield dict(table, row=r, column=c, text=text,
                       w=table['w']/len(row)-8, h=table['h']/len(rows))


def check_text(obj, fonts, visible, report):
    parts = table_cells(obj) if obj['kind'] == 'table' else (obj,)
    for part in parts:
        if not part.get('text') or not part.get('fontSize'):
            continue
        location = {k: part[k] for k in ('row', 'column') if k in part}
        family = part.get('fontFamily') or ''
        path = fonts.get(family.casefold())
        if fonts and family and not family.startswith('+') and not path:
            report('missing_font', [obj], 'Choose an installed font.', family=family, **location)
        w, h = _measure(part, path)
        if obj['kind'] == 'text':
            visible[obj['id']] = _ink_box(obj, w, h)
        if w > part['w']+1 or h > part['h']+1:
            report('text_overflow', [obj], 'Increase the text area or reduce font size.', **location,
                   suggested=dict(w=max(part['w'], math.ceil(w)), h=max(part['h'], math.ceil(h))))


def missing_glyphs(items):
    """Yield only characters that no available PDF font can represent."""
    from pdf_fonts import resolve
    for item in items:
        if item['kind'] in ('line', 'polyline', 'image'):
            continue
        labels = list(item.get('labels', []))
        labels.extend(cell for row in item.get('rows', []) for cell in row)
        if item.get('text'):
            labels.append(item['text'])
        parts = item.get('cells') or [dict(item, text=''.join(labels))]
        for part in parts:
            family = part.get('fontFamily') or 'Arial'
            missing = set()
            for run in part.get('runs') or [part]:
                for char in set(run.get('text', '')):
                    if ord(char) > 127 and not resolve(char, family, run.get('italic', False), part.get('bold', False)):
                        missing.add(char)
            if missing:
                yield item['id'], family, ''.join(sorted(missing))
