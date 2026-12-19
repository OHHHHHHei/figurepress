"""Shared object selection, compact responses and per-page change batches."""

from fields import _list, _text


def _matches(record, needle):
    for key in ('id', 'name', 'label'):
        if needle in record.get(key, '').casefold():
            return True
    return any(needle in cell.casefold() for row in record.get('rows', []) for cell in row)


def select(objects, describe, key, *, summary, ids=None, query=None, fields=None, compact=False):
    """Filter before projection. Keep the original full response when no options are supplied."""
    if ids is None:
        ids = objects.keys()
    else:
        ids = dict.fromkeys(_text(i, 'id') for i in _list(ids, 'ids'))
        missing = ids.keys() - objects.keys()
        if missing:
            raise ValueError(f'unknown object IDs: {sorted(missing)}')
    if type(compact) is not bool:
        raise ValueError('compact must be a boolean')
    if fields is not None:
        fields = list(dict.fromkeys(_text(f, 'field') for f in _list(fields, 'fields')))
    elif compact:
        fields = ['id', 'name', 'label'] if key == 'shapes' else ['id', 'label']
    needle = _text(query, 'query').casefold() if query is not None else ''
    records = []
    lightweight = bool(fields) and set(fields) <= {'id', 'name', 'parent', 'label', 'rows'}
    for ident in ids:
        if needle or lightweight:
            record = summary(ident, *objects[ident])
            if needle and not _matches(record, needle):
                continue
        if not lightweight:
            record = describe(ident, *objects[ident])
        if compact:
            records.append([record.get(f) for f in fields])
        elif fields:
            records.append({f: record[f] for f in fields if f in record})
        else:
            records.append(record)
    return {key: records, **({'columns': fields} if compact else {})}


def batches(changes, selector, default):
    """Group ordered edits by native slide number or page name without mutating the input."""
    result = {}
    for raw in _list(changes, 'changes'):
        if not isinstance(raw, dict):
            raise ValueError('each change must be an object')
        change = raw.copy()
        target = change.pop(selector, default)
        if selector == 'slide' and (type(target) is not int or target < 1):
            raise ValueError('slide must be a positive integer')
        if selector == 'page' and target is not None:
            _text(target, 'page')
        result.setdefault(target, []).append(change)
    return result
