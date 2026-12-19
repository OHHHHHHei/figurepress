"""Compare and merge FigurePress scenes with supported native documents."""

from pathlib import Path
import json
import math

from native_scene import read_native
from scene import normalize


EDITABLE = set('xywh text runs fill stroke strokeWidth textColor fontSize fontFamily bold italic align '
               'from to fromSide toSide fromOffset toOffset x1 y1 x2 y2 via control route bus points closed '
               'rows labels values'.split())


def _canonical_runs(value):
    if not isinstance(value, list):
        return value
    merged = []
    for run in value:
        if not isinstance(run, dict):
            merged.append(run)
            continue
        current = {key: run[key] for key in ('italic', 'script') if key in run}
        if merged and all(merged[-1].get(key) == current.get(key) for key in ('italic', 'script')):
            merged[-1]['text'] += run.get('text', '')
        else:
            merged.append({'text': run.get('text', ''), **current})
    return merged


def _same(a, b):
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return math.isclose(a, b, rel_tol=0, abs_tol=.01)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b))
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_same(a[k], b[k]) for k in a)
    return a == b


def _changes(before, after):
    left = {item['id']: item for item in before['items']}
    right = {item['id']: item for item in after['items']}
    result, issues = [], []
    for ident in sorted(left.keys() | right.keys()):
        a, b = left.get(ident), right.get(ident)
        if a is None:
            issues.append(dict(id=ident, reason='Object was added in the native document.'))
            continue
        if b is None:
            issues.append(dict(id=ident, reason='Object was removed in the native document.'))
            continue
        if a.get('kind') != b.get('kind'):
            issues.append(dict(id=ident, reason=f'Object kind changed from {a.get("kind")} to {b.get("kind")}.'))
            continue
        change = {'id': ident}
        ignored = set()
        if a['kind'] in ('line', 'polyline'):
            ignored |= {'fontFamily', 'fontSize', 'textColor', 'bold', 'italic', 'align'}
        if a['kind'] == 'line' and a.get('from') and a.get('to'):
            ignored |= {'x1', 'y1', 'x2', 'y2'}
        if a.get('dataset') or a.get('binding'):
            ignored |= {'rows', 'labels', 'values'}
        if not a.get('text') and not a.get('runs'):
            ignored |= {'fontFamily', 'fontSize', 'textColor', 'bold', 'italic', 'align'}
        if a['kind'] == 'chart':
            ignored |= {'fontFamily', 'fontSize', 'textColor', 'bold', 'italic', 'align'}
        for field in EDITABLE - ignored:
            if field in a or field in b:
                left_value, right_value = a.get(field), b.get(field)
                if field == 'runs':
                    left_value, right_value = _canonical_runs(left_value), _canonical_runs(right_value)
                if field == 'runs' and left_value and not right_value and a.get('text') == b.get('text'):
                    continue
                if field in ('bold', 'italic') and 'runs' in a:
                    continue
                if not _same(left_value, right_value):
                    change[field] = b.get(field)
        if len(change) > 1:
            result.append(change)
    return result, issues


def _dataset_changes(before, after):
    changes = []
    left, right = before.get('datasets', {}), after.get('datasets', {})
    for name in sorted(left.keys() | right.keys()):
        if name not in left or name not in right:
            continue
        a, b = left[name], right[name]
        rows = []
        for index, (old_label, old_value) in enumerate(zip(a['labels'], a['values']), 1):
            new_label, new_value = b['labels'][index-1], b['values'][index-1]
            row = {'index': index}
            if old_label != new_label:
                row['label'] = new_label
            if not _same(old_value, new_value):
                row['value'] = new_value
            if len(row) > 1:
                rows.append(row)
        if rows:
            owner = next((item['id'] for item in before['items'] if item.get('dataset') == name or item.get('binding', {}).get('dataset') == name), None)
            if owner:
                changes.append(dict(id=owner, data=rows))
    return changes


def inspect_changes(source, native):
    """Return stable-ID edits between a JSON scene and a native page."""
    source_path = Path(source).expanduser().resolve()
    raw = json.loads(source_path.read_text(encoding='utf-8'))
    before = normalize(raw, source_path.parent)
    imported, issues = read_native(native, datasets=raw.get('datasets', {}))
    if imported is None:
        return {'source': str(source_path), 'native': str(Path(native).resolve()), 'changes': [], 'issues': issues}
    native_data = imported.get('datasets', {})
    if raw.get('datasets') and not native_data:
        issues.append({'id': 'datasets', 'reason': 'Native file has no recoverable FigurePress dataset bindings.'})
    after = normalize(imported)
    changes, object_issues = _changes(before, after)
    data_changes = _dataset_changes(
        {'datasets': raw.get('datasets', {}), 'items': before['items']},
        {'datasets': native_data, 'items': after['items']})
    return {'source': str(source_path), 'native': str(Path(native).resolve()),
            'changes': data_changes + changes,
            'issues': issues + object_issues, 'objects': len(after['items'])}


def sync_scene(source, native, output, formats=None):
    """Write native edits into a new JSON scene and regenerate requested formats."""
    result = inspect_changes(source, native)
    if result['issues']:
        result['output'] = None
        return result
    from scene_edit import edit_scene
    written = edit_scene(source, output, result['changes'], formats)
    return {**result, **written}


def write_imported_scene(source, output, formats=None, *, slide=1, page=None):
    """Persist a native-page import and optionally render its editable outputs."""
    from render import render_figure
    source = Path(source).expanduser().resolve()
    stem = Path(output).expanduser().resolve()
    if stem.suffix.lower() == '.json':
        stem = stem.with_suffix('')
    scene, issues = read_native(source, slide=slide, page=page)
    if issues or scene is None:
        return {'source': str(source), 'files': {}, 'issues': issues}
    target = Path(str(stem)+'.json')
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(scene, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    result = render_figure(scene, stem, formats, target.parent)
    result['files']['json'] = str(target)
    result['source'] = str(source)
    result['issues'] = []
    return result
