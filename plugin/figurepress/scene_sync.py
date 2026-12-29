"""Compare, merge and convert FigurePress scenes and native documents."""

from copy import deepcopy
from pathlib import Path
import math

from groups import translate
from native_scene import read_native
from plots import derived_fields, plot_sources
from vector_path import commands
from scene_edit import apply_revision, output_stem, write_revision
from scene import normalize
from scene_schema import load_scene, migrate_scene


# Only coordinates and display sizes can be rounded by the native file format.
GEOMETRY = {'x', 'y', 'w', 'h', 'rotation', 'x1', 'y1', 'x2', 'y2', 'points', 'via', 'control',
            'strokeWidth', 'fontSize', 'radius', 'd'}
TEXT_STYLE = {'fontFamily', 'fontSize', 'textColor', 'bold', 'italic', 'align'}
SIZE_INPUTS = {'w', 'h', 'text', 'runs', 'data', 'fontSize', 'fontFamily', 'bold', 'italic'}
EDITABLE = GEOMETRY | TEXT_STYLE | {
    'text', 'runs', 'fill', 'stroke', 'arrow', 'dashed', 'closed', 'role',
    'from', 'to', 'fromSide', 'toSide', 'fromOffset', 'toOffset', 'route', 'bus',
    'rows', 'headers', 'labels', 'values',
}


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


def _same(field, a, b):
    if field in GEOMETRY:
        if field == 'd' and a and b:
            return _same('points', commands(a), commands(b))
        if isinstance(a, (int, float)) and isinstance(b, (int, float)):
            return math.isclose(a, b, rel_tol=0, abs_tol=.01)
        if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
            return len(a) == len(b) and all(_same(field, x, y) for x, y in zip(a, b))
    return a == b


def _editable(item):
    """Remove computed fields that cannot be written back alongside their source."""
    item = item.copy()
    if item['kind'] == 'line':
        for end, suffix in [('from', '1'), ('to', '2')]:
            if end in item:
                del item['x'+suffix], item['y'+suffix]
        if item.get('route'):
            item.pop('via', None)
    if 'binding' in item:
        if item['kind'] == 'table':
            item['headers'] = item.pop('rows')[0]
        elif item['kind'] == 'chart':
            del item['labels'], item['values']
        else:
            del item['text']
    if 'runs' in item:
        item['runs'] = _canonical_runs(item['runs'])
    item.setdefault('rotation', 0)
    item.setdefault('dashed', False)
    return item


def _snapshot(raw, base_dir=None):
    scene = normalize(raw, base_dir)
    return {item['id']: _editable(item) for item in scene['items']}


def _fields_changed(a, b):
    fields = EDITABLE & (a.keys() | b.keys())
    if a['kind'] in ('line', 'polyline', 'chart') or not (a.get('text') or a.get('binding')):
        fields -= TEXT_STYLE
    if 'runs' in a:
        fields -= {'bold', 'italic'}
        if 'runs' not in b and a.get('text') == b.get('text'):
            fields.discard('runs')
    return {field: b.get(field) for field in sorted(fields) if not _same(field, a.get(field), b.get(field))}


def _row_changes(before, after):
    """The binding comparison has already checked the dataset name and row count."""
    rows = []
    for index in range(len(before['values'])):
        changed = {field: after[field+'s'][index] for field in ('label', 'value')
                   if before[field+'s'][index] != after[field+'s'][index]}
        if changed:
            rows.append(dict(index=index+1, **changed))
    return rows


def _scene_changes(before, after, base_data, new_data, side):
    """Collect data and style edits on the same ID without overwriting either."""
    changes, issues = {}, []
    owners = {}
    for ident, item in before.items():
        if 'binding' in item:
            owners.setdefault(item['binding']['dataset'], ident)
    for name, ident in owners.items():
        if name in new_data and len(base_data[name]['values']) == len(new_data[name]['values']):
            rows = _row_changes(base_data[name], new_data[name])
            if rows:
                changes[ident] = {'data': rows}
    for ident in sorted(before.keys() | after.keys()):
        a, b = before.get(ident), after.get(ident)
        if a is None:
            reason = 'Object was added'
        elif b is None:
            reason = 'Object was removed'
        elif a['kind'] != b['kind']:
            reason = f'Object kind changed from {a["kind"]} to {b["kind"]}'
        elif a.get('binding') != b.get('binding'):
            reason = 'Dataset binding or row count changed'
        else:
            fields = _fields_changed(a, b)
            if fields:
                changes.setdefault(ident, {}).update(fields)
            continue
        issues.append(dict(id=ident, reason=f'{reason} in the {side}.'))
    return changes, issues


def _plot_moves(before, after, raw, changes, issues=None):
    """Fold a native group translation into one source edit without freezing its samples."""
    plots = dict(plot_sources(raw['items']))
    if not plots or not changes:
        return
    members = {name: [] for name in plots}
    for ident, item in before.items():
        parents = item.get('groups')
        if parents and parents[-1] in plots:
            members[parents[-1]].append(ident)
    for name, ids in members.items():
        axis = name + '-x-axis'
        if (plots[name] is not None and axis in before
                and {'x1', 'y1'} <= after.get(axis, {}).keys()):
            dx, dy = (after[axis][k]-before[axis][k] for k in ('x1', 'y1'))
            move = {k: v for k, v in [('dx', dx), ('dy', dy)] if not _same('x', v, 0)}
            if move and all(i in after and _translated(before[i], after[i], dx, dy) for i in ids):
                changes[name] = move
                for ident in ids:
                    fields = changes.get(ident)
                    if fields:
                        for field in fields.keys() & _POSITION:
                            del fields[field]
                        if not fields:
                            del changes[ident]
        if issues is not None:
            for ident in ids:
                locked = derived_fields(ident[len(name)+1:])
                if locked.intersection(changes.get(ident, {})):
                    issues.append(dict(id=ident, reason='Edit data, ticks or placement in the linePlot source.'))


_POSITION = {'x', 'y', 'x1', 'x2', 'y1', 'y2', 'via', 'points'}


def _translated(previous, current, dx, dy):
    expected = translate(previous, '', dx, dy)
    return all(_same(k, expected.get(k), current.get(k)) for k in _POSITION)


def _native_changes(base, raw, native):
    imported, issues = read_native(native, datasets=raw.get('datasets', {}), partial=True)
    if imported is None:
        return {}, issues, 0
    after = _snapshot(imported)
    changes, structural = _scene_changes(base, after, raw.get('datasets', {}),
                                         imported.get('datasets', {}), 'native document')
    _plot_moves(base, after, raw, changes, issues)
    return changes, issues + structural, len(after)


def _inspect(raw, source, native):
    changes, issues, count = _native_changes(_snapshot(raw, source.parent), raw, native)
    return {'source': str(source), 'native': str(Path(native).expanduser().resolve()),
            'changes': [dict(id=ident, **fields) for ident, fields in changes.items()],
            'issues': issues, 'objects': count, 'partial': bool(issues)}


def inspect_changes(source, native):
    """Return stable-ID edits between a JSON scene and a native page."""
    raw, path = load_scene(source)
    return _inspect(raw, path, native)


def _merge_data(base, current, native):
    """Apply only native cells missing from the current revision."""
    current_rows = {row['index']: row for row in current}
    merged, conflicts = [], []
    for row in native:
        index = row['index']
        existing = current_rows.get(index, {})
        patch = {'index': index}
        for field in ('label', 'value'):
            if field not in row:
                continue
            if field not in existing:
                patch[field] = row[field]
            elif existing[field] != row[field]:
                conflicts.append(dict(field=f'data[{index}].{field}', base=base[field+'s'][index-1],
                                      current=existing[field], native=row[field]))
        if len(patch) > 1:
            merged.append(patch)
    return merged, conflicts


def _restore_spacing(original, revised):
    """Reset only layout gaps in a scratch copy, keeping authored positions."""
    previous = {item['id']: item for item in original}
    for item in revised:
        old = previous.get(item['id'])
        if not old or old['kind'] != item['kind']:
            continue
        for key in ('gap', 'siblingGap', 'gapX', 'gapY'):
            if key in old:
                item[key] = old[key]
            else:
                item.pop(key, None)
        if 'items' in item:
            _restore_spacing(old.get('items', []), item['items'])


def _remove_reflow_moves(before, local, incoming, base, current, directory):
    """Distinguish a sibling's automatic displacement from an authored position edit."""
    shared = [(ident, axis) for ident, fields in incoming.items() for axis in ('x', 'y')
              if axis in fields and axis in local.get(ident, {})]
    if not shared:
        return

    # If the coordinate returns to its base value with the old sizes and gaps,
    # layout alone accounts for the apparent local move.
    probe = deepcopy(current)
    _restore_spacing(base['items'], probe['items'])
    for ident, fields in local.items():
        sizes = {k: before[ident][k] for k in ('w', 'h') if k in fields}
        if sizes:
            probe.setdefault('overrides', {}).setdefault(ident, {}).update(sizes)
    if probe == current:
        return
    fixed = _snapshot(probe, directory)
    for ident, axis in shared:
        if _same(axis, fixed[ident][axis], before[ident][axis]):
            del local[ident][axis]


def _manual_positions(base, current, local):
    """Reapply explicit local moves after incoming edits resize their siblings."""
    original = base.get('overrides', {})
    for ident, patch in current.get('overrides', {}).items():
        old = original.get(ident, {})
        fields = local.get(ident, {})
        position = {}
        for axis in ('x', 'y'):
            if axis in fields and any(k in patch and patch[k] != old.get(k) for k in (axis, 'd'+axis)):
                position[axis] = fields[axis]
        if position:
            yield dict(id=ident, **position)


def merge_scene(base, current, native, output, formats=None):
    """Three-way merge native edits and current JSON edits over a common base."""
    base_raw, base_path = load_scene(base)
    current_raw, current_path = load_scene(current)
    before = _snapshot(base_raw, base_path.parent)
    now = _snapshot(current_raw, current_path.parent)
    base_data = base_raw.get('datasets', {})
    local, current_issues = _scene_changes(before, now, base_data, current_raw.get('datasets', {}), 'current JSON')
    _plot_moves(before, now, base_raw, local)
    incoming, native_issues, _ = _native_changes(before, base_raw, native)
    issues = current_issues + native_issues
    if not issues:
        _remove_reflow_moves(before, local, incoming, base_raw, current_raw, current_path.parent)
    changes, conflicts = [], []
    for ident, incoming_fields in incoming.items():
        existing = local.get(ident, {})
        patch = {'id': ident}
        for field, value in incoming_fields.items():
            if field == 'data':
                data = base_data[before[ident]['binding']['dataset']]
                rows, problems = _merge_data(data, existing.get('data', []), value)
                conflicts.extend(dict(id=ident, **problem) for problem in problems)
                if rows:
                    patch[field] = rows
            elif field not in existing:
                patch[field] = value
            elif not _same(field, existing[field], value):
                base_value = 0 if field in ('dx', 'dy') else before[ident].get(field)
                conflicts.append(dict(id=ident, field=field, base=base_value,
                                      current=existing[field], native=value))
        if len(patch) > 1:
            changes.append(patch)
    if conflicts or issues:
        return {'merged': False, 'output': None, 'conflicts': conflicts, 'issues': issues}
    if any(SIZE_INPUTS.intersection(patch) for patch in changes):
        changes.extend(_manual_positions(base_raw, current_raw, local))
    written = apply_revision(current_raw, current_path.parent, output, changes, formats)
    return {**written, 'merged': True, 'output': written['files']['json'], 'conflicts': [], 'issues': []}


def sync_scene(source, native, output, formats=None):
    """Write native edits into a new JSON scene and regenerate requested formats."""
    raw, path = load_scene(source)
    result = _inspect(raw, path, native)
    if result['issues']:
        return {**result, 'output': None}
    written = apply_revision(raw, path.parent, output, result['changes'], formats)
    return {**result, **written}


def write_imported_scene(source, output, formats=None, *, slide=1, page=None, all_pages=False):
    """Persist one native page, or every page as numbered scene files."""
    source = Path(source).expanduser().resolve()
    stem = output_stem(output)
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
    scene, issues = read_native(source, slide=slide, page=page, partial=True)
    skipped = list(dict.fromkeys(issue['id'] for issue in issues if issue['id'] != 'page'))
    if scene is None:
        return {'source': str(source), 'files': {}, 'issues': issues,
                'imported_objects': 0, 'skipped_objects': skipped}
    result = write_revision(migrate_scene(scene), stem, formats)
    result['source'] = str(source)
    result['issues'] = issues
    result['imported_objects'] = result['objects']
    result['skipped_objects'] = skipped
    return result
