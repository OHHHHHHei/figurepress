"""Read-only diagnostics in 96 dpi page units. Heuristics report candidates for review."""

from collections import Counter, defaultdict
import math

from fields import _list, _text, is_guide
from paper_review import PAPER_CHECKS, review_paper
from data_bindings import disagreements, imported_plots, plot_notice
from spatial import BoxIndex, outside_canvas, rect as _rect
from text_checks import missing_glyphs, check_text, installed_fonts as _fonts
from scene_schema import load_scene
from readability import check_contrast, check_labels, check_phrases, label_expectations, required_phrases
from lanes import Lanes
from routing import crosses
from scene import line_points, normalize, port_position


DEFAULT_CHECKS = ('low_contrast', 'edge_overlap', 'missing_glyph', 'outside_canvas', 'missing_font', 'text_overflow', 'overlap',
                  'edge_crossing', 'detached_endpoint', 'misalignment', 'uneven_spacing', 'dataset_mismatch')
CHECKS = DEFAULT_CHECKS + PAPER_CHECKS + ('missing_text', 'label_mismatch')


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


def _siblings(boxes):
    # Compare runs of at least three equal-sized siblings. Ignore unrelated rows and panels.
    sets = defaultdict(list)
    for b in boxes:
        if b.get('role') in ('panel', 'junction', 'annotation'):
            continue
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


def _hits(node, a, b):
    if node['kind'] != 'ellipse':
        return crosses(a, b, _rect(node, 1))
    # Normalize the ellipse to a disk and measure distance to the nearest point on the segment.
    rx, ry = node['w']/2, node['h']/2
    x, y = (a[0]-node['x']-rx)/(rx-1), (a[1]-node['y']-ry)/(ry-1)
    dx, dy = (b[0]-a[0])/(rx-1), (b[1]-a[1])/(ry-1)
    t = max(0, min(1, -(x*dx + y*dy)/(dx*dx + dy*dy or 1)))
    return (x+t*dx)**2 + (y+t*dy)**2 < 1


def _overlaps(index, report):
    for a, b, (ax, ay, ar, ab), (bx, by, br, bb) in index.pairs():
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


def _edges(items, boxes, index, enabled, report):
    lanes = Lanes()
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
            distance = (math.dist((x, y), port_position(node, side, edge.get(key+'Offset', 0.5))) if side else
                        math.hypot(max(l-x, x-r, 0), max(t-y, y-b, 0)))
            if distance > 1:
                report('detached_endpoint', [edge, node], 'Reconnect the endpoint.', terminal=key)
        if 'edge_overlap' in enabled and 'control' not in edge:
            points = edge['points'] if 'points' in edge else line_points(edge)
            for other, length in lanes.conflicts(edge, points):
                report('edge_overlap', [other, edge], 'Separate the paths or declare a shared bus.',
                       length=round(length, 2))
            lanes.reserve(edge, points)
        if 'edge_crossing' not in enabled:
            continue
        path = None
        for node in index.near(edge):
            if node['id'] in (edge.get('from'), edge.get('to')) or min(node['w'], node['h']) <= 2:
                continue
            if node.get('plot_band') and node['plot_band'] == edge.get('bus'):
                continue
            if path is None:
                path = _segments(edge)
            rect = _rect(node, 1)
            if all(rect[0] < x < rect[2] and rect[1] < y < rect[3] for x, y in (path[0][0], path[-1][1])):
                continue
            if any(_hits(node, a, b) for a, b in path):
                report('edge_crossing', [edge, node], 'Route around this object or add waypoints.')


def _check_data(entries, report):
    for (dataset, index, field), copies in disagreements(entries):
        owners = dict.fromkeys(owner.split('/xlsx')[0] for owner, _ in copies)
        report('dataset_mismatch', [{'id': i} for i in owners], 'Correct the linked data entry.',
               dataset=dataset, index=index, field=field, copies=dict(copies))


def _load_view(scene, scene_path, source, slide, page, include_data):
    if sum(v is not None for v in (scene, scene_path, source)) != 1:
        raise ValueError('provide exactly one of scene, scene_path or source')
    if source is not None:
        from document_view import document_view
        return document_view(source, slide=slide, page=page, include_data=include_data)
    directory = None
    if scene_path is not None:
        scene, path = load_scene(scene_path)
        directory = path.parent
    view = normalize(scene, directory)
    if include_data:
        view['data_unchecked'] = {i: plot_notice(name) for i, name in imported_plots(scene['items'])}
    return view


def validate_figure(*, scene=None, scene_path=None, source=None, slide=1, page=None, checks=None, limit=30,
                    target_width_mm=None, required_text=None, expected_labels=None):
    if type(limit) is not int or limit < 1:
        raise ValueError('limit must be a positive integer')
    phrases = required_phrases(required_text)
    labels = label_expectations(expected_labels)
    defaults = DEFAULT_CHECKS if target_width_mm is None else DEFAULT_CHECKS + PAPER_CHECKS
    enabled = set(defaults) if checks is None else {_text(c, 'check') for c in _list(checks, 'checks')}
    if enabled - set(CHECKS):
        raise ValueError(f'unknown checks: {sorted(enabled - set(CHECKS))}')
    if target_width_mm is None and enabled.intersection(PAPER_CHECKS):
        raise ValueError('paper checks require target_width_mm')
    if phrases:
        enabled.add('missing_text')
    elif 'missing_text' in enabled:
        raise ValueError('missing_text requires required_text')
    if labels:
        enabled.add('label_mismatch')
    elif 'label_mismatch' in enabled:
        raise ValueError('label_mismatch requires expected_labels')
    view = _load_view(scene, scene_path, source, slide, page, 'dataset_mismatch' in enabled)
    return check_view(view, enabled, limit, target_width_mm, phrases, labels)


def _obstacle(box):
    # The bounding box of an open draw.io stroke can cover an entire device.
    # Preserve labelled, closed and unrecognized stencils as obstacles.
    if is_guide(box):
        return False
    outline = box.get('outline')
    if box['kind'] == 'stencil' and not box.get('text') and outline and outline['kind'] == 'path':
        return outline['d'].endswith('Z')
    return True


def check_view(view, enabled, limit, target_width_mm=None, phrases=(), labels=None):
    """Check a resolved view without repeating layout, routing or asset loading."""
    boxes = {b['id']: b for b in view['items'] if 'w' in b and b['kind'] not in ('group', 'freeform')}
    # Keep all terminal geometry, but let connectors pass through decorative guides.
    visible = {key: box for key, box in boxes.items() if _obstacle(box)}
    issues, counts = [], Counter()

    def report(code, objects, suggestion, **detail):
        if code in enabled:
            counts[code] += 1
            if len(issues) < limit:
                issues.append(dict(code=code, ids=[o['id'] for o in objects], suggestion=suggestion, **detail))

    if labels:
        check_labels(view['items'], labels, report)
    if phrases:
        check_phrases(view['items'], phrases, report)
    if 'low_contrast' in enabled:
        check_contrast(view, report)
    # Keep print warnings visible even when many layout issues reach the sample limit.
    paper = review_paper(view, target_width_mm, report) if target_width_mm is not None else None
    measure = enabled & {'missing_font', 'text_overflow', 'overlap', 'edge_crossing'}
    fonts = _fonts() if measure else {}
    outside = set()
    if 'outside_canvas' in enabled:
        # Inline reviews reuse the full list already computed for the export.
        outside.update(view['outside_canvas'] if 'outside_canvas' in view else outside_canvas(view))
    for obj in view['items']:
        if obj['id'] in outside:
            report('outside_canvas', [obj], 'Move inside the page or expand the canvas.')
        if measure and (obj.get('text') or obj['kind'] == 'table'):
            check_text(obj, fonts, visible, report)
    glyph_message = None
    if 'missing_glyph' in enabled:
        try:
            for ident, family, chars in missing_glyphs(view['items']):
                report('missing_glyph', [{'id': ident}], 'Install a font covering these characters before PDF export.',
                       family=family, characters=chars)
        except RuntimeError as exc:
            glyph_message = str(exc)
    if 'dataset_mismatch' in enabled:
        _check_data(view.get('data', []), report)
        for ident, message in view.get('data_errors', {}).items():
            report('dataset_mismatch', [{'id': ident}], message)
    index = BoxIndex(visible.values()) if enabled & {'overlap', 'edge_crossing'} else None
    if 'overlap' in enabled:
        _overlaps(index, report)
    if enabled & {'misalignment', 'uneven_spacing'}:
        _alignment(boxes, report)
    if enabled & {'edge_overlap', 'edge_crossing', 'detached_endpoint'}:
        _edges(view['items'], boxes, index, enabled, report)
    result = dict(objects=len(view['items']), counts=dict(counts), issues=issues, truncated=sum(counts.values()) > limit)
    if paper is not None:
        result['paper'] = paper
    if glyph_message:
        result['glyph_check'] = glyph_message
    if 'dataset_mismatch' in enabled:
        if counts['dataset_mismatch']:
            result['data_status'] = 'inconsistent'
        elif view.get('data_unchecked') or not (view.get('data') or any(i.get('binding') for i in view['items'])):
            result['data_status'] = 'unverifiable'
        else:
            result['data_status'] = 'consistent'
        if view.get('data_unchecked'):
            result['unverified_data'] = view['data_unchecked']
    if view.get('skipped'):
        result['skipped'] = view['skipped']
    if 'missing_font' in enabled and not fonts:
        result['font_check'] = 'unavailable (requires fontconfig)'
    return result
