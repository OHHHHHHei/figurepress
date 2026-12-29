"""Apply small edits to source JSON, preserving layout constructs and asset paths."""

import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from data_bindings import check_plot_updates, datasets, imported_plots, updates_for
from fields import _list, _number, _text
from layout import expand, root_items
from composition import Sizing
from plots import plot_sources
from render import render_figure
from scene_schema import load_scene
from scene import normalize
from themes import scene_theme
from vector_path import transform


def _patch(item, fields, original):
    if original['kind'] == 'path' and ('dx' in fields or 'dy' in fields):
        data = fields.get('d', item.get('d', original['d']))
        dx, dy = (_number(fields.pop(axis, 0), axis) for axis in ('dx', 'dy'))
        fields['d'] = transform(data, dx, dy)
    for axis in 'xy':
        delta = 'd'+axis
        if original['kind'] == 'repeat':
            continue  # dx/dy on a repeat specify its stride.
        if delta in fields and axis in fields:
            raise ValueError(f'choose {axis} or {delta}')
        if item is not original and axis in original and (delta in fields or axis in fields):
            # A generated child follows its layout. Migrate an old absolute override
            # when it is next positioned, including repeated edits in one batch.
            origin = original[axis]
            position = item.pop(axis, origin + item.get(delta, 0))
            if axis in fields:
                fields[delta] = _number(fields.pop(axis), axis) - origin
            else:
                fields[delta] = position - origin + _number(fields[delta], delta)
        elif delta in fields:
            position = item.get(axis, original.get(axis, 0))
            fields[axis] = _number(position, axis) + _number(fields.pop(delta), delta)
    if 'text' in fields and 'runs' not in fields and ('runs' in original or 'runs' in item):
        fields['runs'] = None
    if 'runs' in fields and 'text' not in fields and ('text' in original or 'text' in item):
        fields['text'] = None
    for name, value in fields.items():
        if value is None and item is original:
            item.pop(name, None)
        else:
            item[name] = value


def _expanded_items(scene, sources, origin, changes):
    theme = scene_theme(scene)
    sizing = Sizing(scene.get('defaults', {}), scene.get('overrides', {}), sources)
    items = {obj['id']: obj for raw in scene['items'] for _, obj in expand(raw, theme, sizing)}
    # Only a direct annotation edit needs final, post-routing coordinates.
    labels = {key+'-label' for key, item in items.items() if item['kind'] == 'line' and 'label' in item}
    if labels and any(isinstance(c, dict) and c.get('id') in labels for c in changes):
        for item in normalize(scene, origin)['items']:
            if item['id'] in labels:
                items[item['id']] = item
    return items


def _apply(scene, changes, origin):
    if not isinstance(scene, dict):
        raise ValueError('source must be a JSON scene object')
    items = root_items(scene)
    scene['items'] = items
    if any(not isinstance(i, dict) or not isinstance(i.get('id'), str) for i in items):
        raise ValueError('each scene object requires an id')
    roots = {obj['id']: obj for obj in items}
    sources = datasets(scene.get('datasets', {}))
    expanded = _expanded_items(scene, sources, origin, changes)
    roots.update((name, item) for name, item in plot_sources(items) if item is not None)
    updated, writes, links = {}, [], {}
    moves = []
    layout_changed = False
    for change in changes:
        if not isinstance(change, dict):
            raise ValueError('each change must be an object')
        fields = change.copy()
        if 'id' not in fields and 'dataset' in fields:
            name = _text(fields.pop('dataset'), 'dataset')
            if name not in sources or fields.keys() != {'data'}:
                raise ValueError('a dataset edit needs an existing dataset and data')
            # Keep source writes distinct from object IDs, but check both for conflicts together.
            key = ('dataset', name)
            links[key] = dict(dataset=name, role='series', count=len(sources[name]))
            writes.append(dict(id=key, data=fields['data']))
            updated[name] = None
            continue
        ident = _text(fields.pop('id', None), 'id')
        if not fields or 'kind' in fields:
            raise ValueError('supply editable fields and keep the original kind')
        original = roots.get(ident, expanded.get(ident))
        if original is None:
            raise ValueError(f'unknown scene ID {ident!r}')
        updated[ident] = None
        if 'data' in fields:
            name = original.get('dataset')
            if name not in sources:
                raise ValueError('data edits require a linked object')
            links[ident] = dict(dataset=name, role=original['kind'], count=len(sources[name]))
            writes.append(dict(id=ident, data=fields.pop('data')))
        target = roots.get(ident)
        if fields and target is None:
            target = scene.setdefault('overrides', {}).setdefault(ident, {})
            position = {k: fields.pop(k) for k in ('x', 'y', 'dx', 'dy') if k in fields}
            if position:
                moves.append((ident, position))
        if fields:
            _patch(target, fields, original)
            layout_changed = True
    updates = updates_for(writes, links)
    if updates:
        check_plot_updates(updates, (name for _, name in imported_plots(items)))
    for (name, index, field), text in updates.items():
        scene['datasets'][name][field+'s'][index-1] = text if field == 'label' else json.loads(text)
    # A resized sibling or longer label moves the layout origin of a generated child.
    # Resolve absolute coordinates against the new geometry, in the original edit order.
    if moves and (layout_changed or writes):
        expanded = _expanded_items(scene, datasets(scene.get('datasets', {})), origin, changes)
    for ident, position in moves:
        if ident not in expanded:
            raise ValueError(f'unknown scene ID {ident!r} after layout')
        _patch(scene['overrides'][ident], position, expanded[ident])
    return list(updated)


def _rebase(item, old, new):
    if item.get('src') and not item['src'].startswith('data:image/') and not Path(item['src']).is_absolute():
        item['src'] = os.path.relpath(old/item['src'], new)
    for child in item.get('items', []):
        _rebase(child, old, new)


def edit_scene(source, output, changes, formats=None, *, review=None):
    """Write a revised JSON scene and render all requested formats from that revision."""
    source = Path(source).expanduser().resolve()
    if source.suffix.lower() != '.json':
        raise ValueError('source must be a FigurePress scene JSON file')
    scene, _ = load_scene(source)
    return apply_revision(scene, source.parent, output, _list(changes, 'changes'), formats, review=review)


def output_stem(output):
    """Accept either a JSON filename or the prefix shared by all outputs."""
    stem = Path(output).expanduser().resolve()
    return stem.with_suffix('') if stem.suffix.lower() == '.json' else stem


def apply_revision(scene, origin, output, changes, formats, *, review=None):
    """Apply a diff to a loaded scene. An empty sync still produces the requested files."""
    stem = output_stem(output)
    updated = _apply(scene, changes, origin) if changes else []
    if origin != stem.parent:
        _rebase(scene, origin, stem.parent)
        for patch in scene.get('overrides', {}).values():
            _rebase(patch, origin, stem.parent)
    result = write_revision(scene, stem, formats, review=review)
    result['updated'] = updated
    return result


def write_revision(scene, stem, formats, *, review=None):
    """Replace the scene JSON only after all requested exports succeed."""
    target = Path(str(stem)+'.json')
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=target.parent, prefix='.figurepress-') as folder:
        staged = Path(folder)/target.name
        staged.write_text(json.dumps(scene, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
        result = render_figure(scene, stem, formats, target.parent, review=review)
        staged.replace(target)
    result['files']['json'] = str(target)
    return result
