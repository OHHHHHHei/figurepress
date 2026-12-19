"""Read-only diagnostics in 96 dpi page units. Heuristics report candidates for review."""

from collections import Counter, defaultdict
from functools import lru_cache
from itertools import combinations
import json
import math
from pathlib import Path
import shutil
import subprocess
import unicodedata

from fields import _list, _text
from groups import bounds
from render import _line_extrema
from routing import crosses
from scene import line_points, normalize, port_position


CHECKS = ('outside_canvas', 'missing_font', 'text_overflow', 'overlap', 'edge_crossing',
          'detached_endpoint', 'misalignment', 'uneven_spacing')


@lru_cache(maxsize=1)
def _fonts():
    tool = shutil.which('fc-list')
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


def _measure(obj, path):
    size = obj['fontSize']
    font = _font(path) if path else None

    def width(text):
        if font and hasattr(font, 'getlength'):
            return font.getlength(text)*size/100
        return size*sum(1 if unicodedata.east_asian_width(c) in 'WF' else 0.55 for c in text)

    lines = obj['text'].split('\n')
    if obj.get('runs'):
        w = sum(width(r['text'])*(0.72 if r.get('script') else 1) for r in obj['runs'])
    else:
        w = max(map(width, lines))
    return w*(1.04 if obj.get('bold') else 1), len(lines)*size*1.12


def _segments(item):
    if item['kind'] == 'polyline':
        points = item['points']
    elif 'control' in item:
        a, b, c = line_points(item)
        points = [tuple((1-t)**2*x + 2*t*(1-t)*y + t*t*z for x, y, z in zip(a, b, c))
                  for t in (i/24 for i in range(25))]
    else:
        points = line_points(item)
    return list(zip(points, points[1:]))


def _rect(obj, inset=0):
    x, y, w, h = bounds(obj)
    return x+inset, y+inset, x+w-inset, y+h-inset


def _siblings(boxes):
    # Compare runs of at least three equal-sized siblings. Ignore unrelated rows and panels.
    sets = defaultdict(list)
    for b in boxes:
        if b['kind'] not in ('ellipse', 'rect', 'rectangle', 'roundRect', 'diamond'):
            continue
        key = (b.get('groups') or b.get('parent'), b['kind'], round(b['w']), round(b['h']))
        sets[key].append(b)
    for group in sets.values():
        for axis, cross, size in [('x', 'y', 'w'), ('y', 'x', 'h')]:
            row = []
            for b in sorted(group, key=lambda b: b[cross]):
                if row and b[cross]-row[0][cross] > 6:
                    if len(row) >= 3:
                        yield sorted(row, key=lambda b: b[axis]), axis, cross, size
                    row = []
                row.append(b)
            if len(row) >= 3:
                yield sorted(row, key=lambda b: b[axis]), axis, cross, size


def _ink_box(obj, width, height):
    # Text frames include generous authoring margins. Only compare their visible label area.
    width, height = min(width, obj['w']), min(height*0.84, obj['h'])
    factor = {'left': 0, 'center': 0.5, 'right': 1}.get(obj.get('align'), 0.5)
    x = obj['x'] + (obj['w']-width)*factor
    return dict(obj, x=x, y=obj['y']+(obj['h']-height)/2, w=width, h=height)


def _hits(node, a, b):
    if node['kind'] != 'ellipse':
        return crosses(a, b, _rect(node, 1))
    # Normalize the ellipse to a disk and measure distance to the nearest point on the segment.
    rx, ry = node['w']/2, node['h']/2
    x, y = (a[0]-node['x']-rx)/(rx-1), (a[1]-node['y']-ry)/(ry-1)
    dx, dy = (b[0]-a[0])/(rx-1), (b[1]-a[1])/(ry-1)
    t = max(0, min(1, -(x*dx + y*dy)/(dx*dx + dy*dy or 1)))
    return (x+t*dx)**2 + (y+t*dy)**2 < 1


def _overlaps(visible, report):
    for a, b in combinations(visible.values(), 2):
        ax, ay, ar, ab = _rect(a)
        bx, by, br, bb = _rect(b)
        dx, dy = min(ar, br)-max(ax, bx), min(ab, bb)-max(ay, by)
        if min(dx, dy) <= 1:
            continue
        # Decorative backplates, stacked feature maps and contained labels are intentional.
        if a.get('stack') and a['stack'] == b.get('stack'):
            continue
        if not a.get('text') and ax <= bx and ay <= by and ar >= br and ab >= bb:
            continue
        if not b.get('text') and bx <= ax and by <= ay and br >= ar and bb >= ab:
            continue
        report('overlap', [a, b], 'Review stacking or separate the boxes.', overlap=[round(dx, 2), round(dy, 2)])


def _alignment(boxes, report):
    for row, axis, cross, size in _siblings(boxes.values()):
        positions = [b[cross] for b in row]
        gaps = [b[axis]-a[axis]-a[size] for a, b in zip(row, row[1:])]
        if min(gaps) < -0.01:
            continue
        if max(positions)-min(positions) > 1:
            report('misalignment', row, f'Align the {cross} coordinates.', suggested={cross: sorted(positions)[len(row)//2]})
        if max(gaps)-min(gaps) > 2:
            report('uneven_spacing', row, f'Distribute evenly along {axis}.', gap=round(sum(gaps)/len(gaps), 2))


def _edges(items, boxes, visible, enabled, report):
    for edge in items:
        if edge['kind'] not in ('line', 'polyline') or edge.get('closed'):
            continue
        for key, i in [('from', '1'), ('to', '2')]:
            if key not in edge:
                continue
            node = boxes.get(edge[key])
            if node is None:
                if not any(obj['id'] == edge[key] for obj in items):
                    report('detached_endpoint', [edge], 'Choose a valid terminal.', terminal=key)
                continue
            x, y = edge['x'+i], edge['y'+i]
            side = edge.get(key+'Side')
            l, t, r, b = _rect(node)
            distance = (math.dist((x, y), port_position(node, side)) if side else
                        math.hypot(max(l-x, x-r, 0), max(t-y, y-b, 0)))
            if distance > 1:
                report('detached_endpoint', [edge, node], 'Reconnect the endpoint.', terminal=key)
        if 'edge_crossing' not in enabled:
            continue
        path = _segments(edge)
        for node in visible.values():
            if node['id'] in (edge.get('from'), edge.get('to')) or min(node['w'], node['h']) <= 2:
                continue
            rect = _rect(node, 1)
            if all(rect[0] < x < rect[2] and rect[1] < y < rect[3] for x, y in (path[0][0], path[-1][1])):
                continue
            if any(_hits(node, a, b) for a, b in path):
                report('edge_crossing', [edge, node], 'Route around this object or add waypoints.')


def _load_view(scene, scene_path, source, slide, page):
    if sum(v is not None for v in (scene, scene_path, source)) != 1:
        raise ValueError('provide exactly one of scene, scene_path or source')
    if source is not None:
        from document_view import document_view
        return document_view(source, slide=slide, page=page)
    if scene_path is not None:
        path = Path(scene_path).expanduser().resolve()
        return normalize(json.loads(path.read_text(encoding='utf-8')), path.parent)
    return normalize(scene)


def validate_figure(*, scene=None, scene_path=None, source=None, slide=1, page=None, checks=None, limit=30):
    if type(limit) is not int or limit < 1:
        raise ValueError('limit must be a positive integer')
    enabled = set(CHECKS if checks is None else [_text(c, 'check') for c in _list(checks, 'checks')])
    if enabled - set(CHECKS):
        raise ValueError(f'unknown checks: {sorted(enabled - set(CHECKS))}')
    view = _load_view(scene, scene_path, source, slide, page)
    boxes = {b['id']: b for b in view['items'] if 'w' in b and b['kind'] not in ('group', 'freeform')}
    visible = boxes.copy()
    issues, counts = [], Counter()

    def report(code, objects, suggestion, **detail):
        if code in enabled:
            counts[code] += 1
            if len(issues) < limit:
                issues.append(dict(code=code, ids=[o['id'] for o in objects], suggestion=suggestion, **detail))

    measure = enabled & {'missing_font', 'text_overflow', 'overlap', 'edge_crossing'}
    fonts = _fonts() if measure else {}
    for obj in view['items']:
        if 'outside_canvas' in enabled:
            if obj['kind'] == 'line':
                points = _line_extrema(obj)
            else:
                x, y, u, v = _rect(obj)
                points = [(x, y), (u, v)]
            if any(x < -0.01 or y < -0.01 or x > view['width']+0.01 or y > view['height']+0.01 for x, y in points):
                report('outside_canvas', [obj], 'Move inside the page or expand the canvas.')
        if obj.get('text') and obj.get('fontSize') and measure:
            family = obj.get('fontFamily') or ''
            path = fonts.get(family.casefold())
            if fonts and family and not family.startswith('+') and not path:
                report('missing_font', [obj], 'Choose an installed font.', family=family)
            w, h = _measure(obj, path)
            if obj['kind'] == 'text':
                visible[obj['id']] = _ink_box(obj, w, h)
            if w > obj['w']+1 or h > obj['h']+1:
                report('text_overflow', [obj], 'Increase the text box or reduce font size.',
                       suggested=dict(w=max(obj['w'], math.ceil(w)), h=max(obj['h'], math.ceil(h))))
    if 'overlap' in enabled:
        _overlaps(visible, report)
    if enabled & {'misalignment', 'uneven_spacing'}:
        _alignment(boxes, report)
    if enabled & {'edge_crossing', 'detached_endpoint'}:
        _edges(view['items'], boxes, visible, enabled, report)
    result = dict(objects=len(view['items']), counts=dict(counts), issues=issues, truncated=sum(counts.values()) > limit)
    if view.get('skipped'):
        result['skipped'] = view['skipped']
    if 'missing_font' in enabled and not fonts:
        result['font_check'] = 'unavailable (requires fontconfig)'
    return result
