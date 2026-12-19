"""Compare, merge and convert FigurePress scenes and native documents."""

from pathlib import Path
import json
import math

from native_scene import read_native
from scene import normalize
from scene_schema import load_scene, migrate_scene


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
    """Return supported field changes and structural issues between normalized scenes."""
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
            owner = next((item['id'] for item in before['items']
                          if item.get('dataset') == name or item.get('binding', {}).get('dataset') == name), None)
            if owner:
                changes.append(dict(id=owner, data=rows))
    return changes


def _scene_changes(before, after):
    """Compare two normalized scenes, including their linked datasets."""
    changes, issues = _changes(before, after)
    return _dataset_changes(before, after) + changes, issues


def _load_native_scene(base_raw, native):
    # Keep supported objects available when one native object is outside the
    # importer coverage. The caller still receives the issue list and can
    # decide whether to write the partial result.
    imported, issues = read_native(native, datasets=base_raw.get('datasets', {}), partial=True)
    if imported is None:
        return None, None, issues
    return normalize(imported), imported, issues


def inspect_changes(source, native):
    """Return stable-ID edits between a JSON scene and a native page."""
    source_path = Path(source).expanduser().resolve()
    raw, _ = load_scene(source_path)
    before = dict(normalize(raw, source_path.parent), datasets=raw.get('datasets', {}))
    after, imported, issues = _load_native_scene(raw, native)
    if after is None:
        return {'source': str(source_path), 'native': str(Path(native).resolve()), 'changes': [], 'issues': issues}
    native_data = imported.get('datasets', {}) if imported else {}
    if raw.get('datasets') and not native_data:
        issues.append({'id': 'datasets', 'reason': 'Native file has no recoverable FigurePress dataset bindings.'})
    changes, object_issues = _scene_changes(before, dict(after, datasets=native_data))
    return {'source': str(source_path), 'native': str(Path(native).resolve()),
            'changes': changes, 'issues': issues + object_issues, 'objects': len(after['items']),
            'partial': bool(issues or object_issues)}


def _change_map(changes):
    return {change['id']: {key: value for key, value in change.items() if key != 'id'} for change in changes}


def _base_rows(scene, ident):
    """Return complete dataset rows for the item that owns a data change."""
    def walk(items):
        for item in items or ():
            yield item
            yield from walk(item.get('items'))

    owner = next((item for item in walk(scene.get('items')) if item.get('id') == ident), None)
    if not owner:
        return []
    name = owner.get('dataset') or owner.get('binding', {}).get('dataset')
    data = scene.get('datasets', {}).get(name, {})
    return [{'index': index, 'label': label, 'value': value}
            for index, (label, value) in enumerate(zip(data.get('labels', ()), data.get('values', ())), 1)]


def _merge_data(base, current, native):
    """Merge sparse row-level edits, returning changes and conflict records."""
    base_rows = {row['index']: row for row in base or []}
    current_rows = {row['index']: row for row in current or []}
    native_rows = {row['index']: row for row in native or []}
    merged, conflicts = {}, []
    for index in sorted(set(base_rows) | set(current_rows) | set(native_rows)):
        for field in ('label', 'value'):
            base_value = base_rows.get(index, {}).get(field)
            has_current = field in current_rows.get(index, {})
            has_native = field in native_rows.get(index, {})
            current_value = current_rows.get(index, {}).get(field, base_value)
            native_value = native_rows.get(index, {}).get(field, base_value)
            current_changed = has_current and not _same(current_value, base_value)
            native_changed = has_native and not _same(native_value, base_value)
            if current_changed and native_changed and not _same(current_value, native_value):
                conflicts.append(dict(field=f'data[{index}].{field}', base=base_value,
                                      current=current_value, native=native_value))
            elif native_changed:
                merged.setdefault(index, {'index': index})[field] = native_value
            elif current_changed:
                merged.setdefault(index, {'index': index})[field] = current_value
    return list(merged.values()), conflicts


def merge_scene(base, current, native, output, formats=None):
    """Three-way merge native edits and current JSON edits over a common base."""
    base_path, current_path = Path(base).expanduser().resolve(), Path(current).expanduser().resolve()
    base_raw, _ = load_scene(base_path)
    current_raw, _ = load_scene(current_path)
    base_scene = normalize(base_raw, base_path.parent)
    current_scene = normalize(current_raw, current_path.parent)
    native_scene, imported, issues = _load_native_scene(base_raw, native)
    if native_scene is None:
        return {'merged': False, 'output': None, 'conflicts': [], 'issues': issues}
    base_scene_with_data = dict(base_scene, datasets=base_raw.get('datasets', {}))
    current_scene_with_data = dict(current_scene, datasets=current_raw.get('datasets', {}))
    native_scene_with_data = dict(native_scene, datasets={})
    if imported:
        native_scene_with_data['datasets'] = imported.get('datasets', {})
    current_changes, current_issues = _scene_changes(base_scene_with_data, current_scene_with_data)
    native_changes, native_issues = _scene_changes(base_scene_with_data, native_scene_with_data)
    current_map, native_map = _change_map(current_changes), _change_map(native_changes)
    merged_changes, conflicts = [], []
    for ident in sorted(set(current_map) | set(native_map)):
        fields = {'id': ident}
        for field in sorted(set(current_map.get(ident, {})) | set(native_map.get(ident, {}))):
            c, n = current_map.get(ident, {}).get(field), native_map.get(ident, {}).get(field)
            if field == 'data':
                rows, row_conflicts = _merge_data(_base_rows(base_raw, ident), c, n)
                for conflict in row_conflicts:
                    conflicts.append(dict(id=ident, **conflict))
                if rows:
                    fields[field] = rows
                continue
            if field in current_map.get(ident, {}) and field in native_map.get(ident, {}) and not _same(c, n):
                base_item = next((item for item in base_scene['items'] if item['id'] == ident), {})
                conflicts.append(dict(id=ident, field=field,
                                      base=base_item.get(field), current=c, native=n))
            elif field in native_map.get(ident, {}):
                fields[field] = n
            else:
                fields[field] = c
        if len(fields) > 1:
            merged_changes.append(fields)
    result = {'merged': not conflicts, 'output': None, 'conflicts': conflicts,
              'issues': issues + current_issues + native_issues}
    if conflicts or result['issues']:
        return result
    from scene_edit import edit_scene
    written = edit_scene(current_path, output, merged_changes, formats)
    return {**result, **written, 'merged': True}


def sync_scene(source, native, output, formats=None):
    """Write native edits into a new JSON scene and regenerate requested formats."""
    result = inspect_changes(source, native)
    if result['issues']:
        result['output'] = None
        return result
    from scene_edit import edit_scene
    written = edit_scene(source, output, result['changes'], formats)
    return {**result, **written}


def write_imported_scene(source, output, formats=None, *, slide=1, page=None, all_pages=False):
    """Persist one native page, or every page as numbered scene files."""
    from render import render_figure
    source = Path(source).expanduser().resolve()
    stem = Path(output).expanduser().resolve()
    if stem.suffix.lower() == '.json':
        stem = stem.with_suffix('')
    if all_pages:
        from native_scene import native_page_names
        page_names = native_page_names(source)
        pages = []
        for index, page_name in enumerate(page_names):
            page_stem = stem.with_name(f'{stem.name}-{index + 1}')
            page_result = write_imported_scene(
                source, page_stem, formats, slide=index + 1,
                page=None if source.suffix.lower() == '.pptx' else page_name)
            pages.append(page_result)
        return {'source': str(source), 'pages': pages, 'issues': [i for p in pages for i in p.get('issues', [])]}
    from native_scene import read_native
    scene, issues = read_native(source, slide=slide, page=page, partial=True)
    if scene is None:
        return {'source': str(source), 'files': {}, 'issues': issues}
    target = Path(str(stem)+'.json')
    target.parent.mkdir(parents=True, exist_ok=True)
    scene = migrate_scene(scene)
    target.write_text(json.dumps(scene, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    result = render_figure(scene, stem, formats, target.parent)
    result['files']['json'] = str(target)
    result['source'] = str(source)
    result['issues'] = issues
    result['imported_objects'] = result.get('objects', len(scene.get('items', [])))
    result['skipped_objects'] = [issue.get('id') for issue in issues if issue.get('id') != 'page']
    return result
