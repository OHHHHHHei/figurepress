"""Opt-in print estimates for normalized scenes and native document views."""

import math
import re

from fields import SCRIPT_SCALE, _size
from groups import bounds
from text_checks import table_cells
from vector_export import chart_type_metrics


PAPER_CHECKS = ('small_text', 'small_script', 'heavy_panel', 'excess_accent')
MIN_TEXT_PT, MIN_SCRIPT_PT = 6.0, 4.5
MAX_PANEL_COVERAGE = 0.5
MAX_ACCENTS = 4
SAMPLE_SIZE = 5


def _union_area(rects):
    """Count overlapping panel bounds only once, one vertical strip at a time."""
    xs = sorted({x for r in rects for x in (r[0], r[2])})
    total = 0.0
    for x0, x1 in zip(xs, xs[1:]):
        intervals = sorted((top, bottom) for left, top, right, bottom in rects if left < x1 and x0 < right)
        end = 0
        for top, bottom in intervals:
            total += (x1 - x0) * max(0, bottom - max(top, end))
            end = max(end, bottom)
    return total


def _hierarchy(view, report, missing):
    """Only explicit roles have visual meaning across native representations."""
    width, height = view['width'], view['height']
    panels = [obj for obj in view['items'] if obj.get('role') == 'panel']
    accents = [obj for obj in view['items'] if obj.get('role') == 'accent']
    if not panels and not accents:
        return {'status': 'unmarked'}

    tinted, rects = [], []
    for panel in panels:
        color = (panel.get('fill') or '').lower()
        if color in ('#ffffff', '#fff', 'none', 'transparent', 'white'):
            continue
        if not re.fullmatch(r'#[0-9a-f]{6}', color):
            missing[panel['id']] = 'fill'
            continue
        x, y, w, h = bounds(panel)
        rect = max(0, x), max(0, y), min(width, x+w), min(height, y+h)
        if rect[0] < rect[2] and rect[1] < rect[3]:
            tinted.append(panel)
            rects.append(rect)

    coverage = _union_area(rects) / (width * height)
    if coverage > MAX_PANEL_COVERAGE:
        report('heavy_panel', tinted[:SAMPLE_SIZE], 'Check whether the panel fills help distinguish the branches.',
               advisory=True, coverage=round(coverage, 4), affected=len(tinted))
    if len(accents) > MAX_ACCENTS:
        report('excess_accent', accents[:SAMPLE_SIZE], 'Check which emphasized objects explain the main result.',
               advisory=True, affected=len(accents))
    return dict(status='marked', panel_count=len(panels), tinted_panel_coverage=round(coverage, 4),
                accent_count=len(accents))


def _sizes(item):
    """Yield label sizes in page units. A native chart may not expose its type size."""
    if item['kind'] == 'chart':
        size = chart_type_metrics(item)[0] if item.get('labels') else item.get('fontSize')
        yield 'text', size
        return
    parts = table_cells(item) if item['kind'] == 'table' else (item,)
    for part in parts:
        for run in part.get('runs') or (part,):
            if not (run.get('text') or run.get('label') or '').strip():
                continue
            size = part.get('fontSize')
            if run.get('script'):
                yield 'script', size * SCRIPT_SCALE if size else None
            else:
                yield 'text', size


def _check_sizes(sizes, threshold, code, scale, report):
    """Summarize by object so a large table or diagram cannot fill the issue list."""
    minimum = min(sizes.values(), default=None)
    small = [key for key, pt in sizes.items() if pt < threshold - 1e-9]
    if small:
        sample = sorted(small, key=sizes.get)[:SAMPLE_SIZE]
        report(code, [{'id': key} for key in sample], 'Enlarge the labels or allocate more space on the page.',
               advisory=True, affected=len(small), min_pt=round(minimum, 2), threshold_pt=threshold,
               suggested_font_px=math.ceil(threshold / scale))
    return dict(checked=len(sizes), min_pt=round(minimum, 2) if minimum is not None else None,
                below_threshold=len(small))


def review_paper(view, target_width_mm, report):
    """Estimate print sizes without opening a renderer or changing the drawing."""
    width_mm = _size(target_width_mm, 'target_width_mm')
    width = _size(view['width'], 'width')
    height = _size(view['height'], 'height')
    pt_per_px = width_mm * 72 / (25.4 * width)
    missing = {}
    hierarchy = _hierarchy(view, report, missing)
    sizes = {'text': {}, 'script': {}}
    for item in view['items']:
        ident = item['id']
        for category, px in _sizes(item):
            if not px:
                missing[ident] = 'fontSize'
                continue
            values = sizes[category]
            values[ident] = min(values.get(ident, math.inf), px * pt_per_px)

    result = dict(target_width_mm=width_mm, target_height_mm=round(width_mm * height / width, 2),
                  hierarchy=hierarchy,
                  text=_check_sizes(sizes['text'], MIN_TEXT_PT, 'small_text', pt_per_px, report),
                  script=_check_sizes(sizes['script'], MIN_SCRIPT_PT, 'small_script', pt_per_px * SCRIPT_SCALE, report))
    if missing:
        result['unmeasured'] = dict(count=len(missing), examples=dict(list(missing.items())[:SAMPLE_SIZE]))
    return result
