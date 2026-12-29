"""Explicit, page-local links between dataset entries and their displayed copies."""

from collections import defaultdict
from decimal import Decimal, InvalidOperation

from fields import _fields, _list, _number, _text


def datasets(raw):
    if not isinstance(raw, dict):
        raise ValueError('datasets must be an object')
    result = {}
    for name, spec in raw.items():
        if not _text(name, 'dataset').strip():
            raise ValueError('dataset name must not be empty')
        _fields(spec, {'labels', 'values'}, name)
        labels = [_text(v, 'label') for v in _list(spec.get('labels'), 'labels')]
        values = [_number(v, 'value') for v in _list(spec.get('values'), 'values')]
        if len(labels) != len(values) or any(v < 0 for v in values):
            raise ValueError(f'{name}: supply one nonnegative value per label')
        result[name] = list(zip(labels, values))
    return result


def materialize(raw, sources):
    """Expand references before normal shape validation, retaining only the link."""
    if 'dataset' not in raw:
        return raw, None
    item = raw.copy()
    name = _text(item.pop('dataset'), 'dataset')
    if name not in sources:
        raise ValueError(f'unknown dataset {name!r}')
    rows = sources[name]
    kind = item.get('kind')
    link = dict(dataset=name, role=kind, count=len(rows))
    if kind == 'table' and 'rows' not in item:
        headers = _list(item.pop('headers', ['Category', 'Value']), 'headers')
        if len(headers) != 2:
            raise ValueError('a linked table requires two headers')
        item['rows'] = [headers] + [[label, str(value)] for label, value in rows]
    elif kind == 'chart' and not {'labels', 'values'} & item.keys():
        item['labels'], item['values'] = map(list, zip(*rows))
    elif kind == 'text' and not {'text', 'runs'} & item.keys():
        index, field = item.pop('index', None), item.pop('field', 'value')
        if type(index) is not int or not 1 <= index <= len(rows) or field not in ('label', 'value'):
            raise ValueError('linked text needs a 1-based index and field label or value')
        label, value = rows[index-1]
        item['text'] = label if field == 'label' else str(value)
        link.update(role=field, index=index)
    else:
        raise ValueError('dataset replaces inline data on a table, chart or text label')
    return item, link


def key(link, index=None, field=None):
    return link['dataset'], link['index'] if index is None else index, field or link['role']


def comparable(entry, text):
    if entry[2] == 'label':
        return text
    try:
        number = Decimal(text)
        if number.is_finite() and number >= 0 and float(number) < float('inf'):
            return number
    except (InvalidOperation, ValueError, OverflowError):
        pass
    raise ValueError(f'{entry[0]}[{entry[1]}] needs a finite nonnegative number')


def updates_for(changes, links):
    """Collect explicit writes first so conflicting edits cannot silently win by order."""
    updates = {}

    def put(entry, text):
        value = comparable(entry, _text(text, 'data label'))
        if entry in updates and comparable(entry, updates[entry]) != value:
            raise ValueError(f'conflicting edits for {entry}')
        updates[entry] = text if entry[2] == 'label' else str(value)

    def accept_label(entry, change):
        if 'runs' in change:
            raise ValueError('edit a linked data field with label, not rich text runs')
        if 'label' in change:
            put(entry, change['label'])

    for change in changes:
        link = links.get(change['id'])
        if not link:
            if 'data' in change:
                raise ValueError('data edits require an explicit dataset binding')
            continue
        if link['role'] in ('value', 'label'):
            accept_label(key(link), change)
        if link['role'] == 'table':
            for cell in change.get('cells', []):
                if cell['row'] > 1:
                    field = 'label' if cell['column'] == 1 else 'value'
                    accept_label(key(link, cell['row']-1, field), cell)
        if 'data' in change:
            for row in _list(change['data'], 'data'):
                _fields(row, {'index', 'label', 'value'}, 'data entry')
                index = row.get('index')
                if type(index) is not int or not 1 <= index <= link['count'] or len(row) < 2:
                    raise ValueError('data edits require a 1-based index and label or value')
                if 'label' in row:
                    put(key(link, index, 'label'), row['label'])
                if 'value' in row:
                    put(key(link, index, 'value'), str(_number(row['value'], 'value')))
    return updates


def imported_plots(items, prefix=''):
    """Only static lines in the raw JSON have lost the scale needed for a redraw."""
    for item in items:
        if item['kind'] == 'line' and item.get('plotDataset'):
            yield prefix + item['id'], item['plotDataset']
        elif item['kind'] in ('group', 'repeat'):
            yield from imported_plots(item['items'], prefix + item['id'] + '-')


def plot_notice(name):
    return f'{name}: native linePlot coordinates cannot verify values. Use edit_scene on the original JSON to redraw.'


def check_plot_updates(updates, plots):
    """A native file has the trace but not the source scale, intervals and other series."""
    changed = {entry[0] for entry in updates}
    for name in plots:
        if name in changed:
            raise ValueError(f'Cannot update only part of a dataset. {plot_notice(name)}')


def count_errors(links):
    """Every representation of a dataset on one page must declare the same size."""
    counts = defaultdict(set)
    for link in links.values():
        counts[link['dataset']].add(link['count'])
    return {ident: f"Inconsistent row counts for {link['dataset']}"
            for ident, link in links.items() if len(counts[link['dataset']]) > 1}


def disagreements(entries):
    """Compare numeric values by magnitude, not by display precision."""
    groups = defaultdict(list)
    for entry, owner, text in entries:
        groups[entry].append((owner, text))
    for entry, copies in groups.items():
        try:
            if len({comparable(entry, text) for _, text in copies}) == 1:
                continue
        except ValueError:
            pass
        yield entry, copies


def parse_binding(spec):
    """Validate an explicit recovery request for a single native object."""
    _fields(spec, {'dataset', 'role', 'index', 'count'}, 'bind')
    name = _text(spec.get('dataset'), 'dataset')
    role, count = spec.get('role'), spec.get('count')
    if not name.strip() or role not in ('table', 'chart', 'value', 'label'):
        raise ValueError('bind needs a dataset and role table, chart, value or label')
    if type(count) is not int or count < 1:
        raise ValueError('bind requires the dataset row count, excluding headers')
    if role in ('value', 'label'):
        index = spec.get('index')
        if type(index) is not int or not 1 <= index <= count:
            raise ValueError('bind needs a 1-based index within the dataset')
    elif 'index' in spec:
        raise ValueError('index is for individual data labels only')
    return spec.copy()
