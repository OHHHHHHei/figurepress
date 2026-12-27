"""Apply small edits to source JSON, preserving layout constructs and asset paths."""

import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from data_bindings import datasets, updates_for
from fields import _list, _number, _text
from layout import expand, root_items
from composition import Sizing
from render import render_figure
from scene_schema import load_scene
from themes import scene_theme


def _patch(item, fields, original):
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


def _apply(scene, changes):
    if not isinstance(scene, dict):
        raise ValueError('source must be a JSON scene object')
    items = root_items(scene)
    scene['items'] = items
    if any(not isinstance(i, dict) or not isinstance(i.get('id'), str) for i in items):
        raise ValueError('each scene object requires an id')
    roots = {obj['id']: obj for obj in items}
    theme = scene_theme(scene)
    defaults = scene.get('defaults', {})
    sources = datasets(scene.get('datasets', {}))
    sizing = Sizing(defaults, scene.get('overrides', {}), sources)
    expanded = {obj['id']: obj for raw in items for _, obj in expand(raw, theme, sizing)}
    updated, writes, links = {}, [], {}
    for change in changes:
        if not isinstance(change, dict):
            raise ValueError('each change must be an object')
        fields = change.copy()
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
        if fields:
            # Generated objects keep their stable expanded ID without flattening the layout.
            target = roots.get(ident)
            if target is None:
                target = scene.setdefault('overrides', {}).setdefault(ident, {})
            _patch(target, fields, original)
    for (name, index, field), text in updates_for(writes, links).items():
        scene['datasets'][name][field+'s'][index-1] = text if field == 'label' else json.loads(text)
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


def apply_revision(scene, origin, output, changes, formats, *, review=None):
    """Apply a diff to a loaded scene. An empty sync still produces the requested files."""
    stem = Path(output).expanduser().resolve()
    if stem.suffix.lower() == '.json':
        stem = stem.with_suffix('')
    updated = _apply(scene, changes) if changes else []
    return write_revision(scene, origin, stem, formats, updated, review=review)


def write_revision(scene, origin, stem, formats, updated, *, review=None):
    """Save a revision alongside its exports, keeping relative assets usable."""
    target = Path(str(stem)+'.json')
    if origin != target.parent:
        _rebase(scene, origin, target.parent)
        for patch in scene.get('overrides', {}).values():
            _rebase(patch, origin, target.parent)
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=target.parent, prefix='.figurepress-') as folder:
        staged = Path(folder)/target.name
        staged.write_text(json.dumps(scene, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
        result = render_figure(scene, stem, formats, target.parent, review=review)
        staged.replace(target)
    result['files']['json'] = str(target)
    result['updated'] = updated
    return result
