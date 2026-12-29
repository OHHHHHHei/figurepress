"""Keep generated draw.io chart groups and their bound table/text cells in sync."""

from collections import defaultdict
import json
import re
from urllib.parse import unquote

from data_bindings import check_plot_updates, count_errors, disagreements, key, parse_binding, plot_notice, updates_for
from vector_export import chart_parts


def metadata(style):
    result = {}
    if 'fpPlotDataset' in style:
        result['plot_dataset'] = unquote(style['fpPlotDataset'])
    if 'fpBus' in style:
        result['bus'] = unquote(style['fpBus'])
    if 'fpStack' in style:
        result['stack'] = unquote(style['fpStack'])
    if 'fpRole' in style:
        result['role'] = style['fpRole']
    if 'fpRoute' in style:
        result['route'] = style['fpRoute']
    if 'fpLink' in style:
        link = json.loads(unquote(style['fpLink']))
        part = link.get('part', '')
        cell = re.fullmatch(r'r([1-9]\d*)c([01])', part)
        label = re.fullmatch(r'(label|value)-(\d+)', part)
        if cell:
            link.update(role=('label', 'value')[int(cell[2])], index=int(cell[1]))
        elif label:
            link.update(role=label[1], index=int(label[2])+1)
        result['binding'] = link
    return result


def linked_entries(objects):
    for obj in objects:
        link = obj.get('binding')
        if link and link['role'] in ('label', 'value'):
            yield key(link), obj['id'], obj['label']


def _layout(group, parts, updates):
    count = group['binding']['count']

    def read(field, index):
        obj = parts[f'{field}-{index}']
        return updates.get(key(obj['binding']), obj['label'])

    try:
        chart = dict(**group['geometry'], text=parts['title']['label'] if 'title' in parts else '',
                     fontSize=float(parts['value-0']['style']['fontSize']),
                     labels=[read('label', i) for i in range(count)],
                     values=[float(read('value', i)) for i in range(count)])
        for name, item in chart_parts(chart):
            part = parts[name]
            if name == 'axes':
                start, bend, end = map(list, item['points'])
                geometry = dict(sourcePoint=start, via=[bend], targetPoint=end)
            else:
                geometry = {k: float(format(item[k], '.12g')) for k in 'xywh'}
            changed = {k: v for k, v in geometry.items() if v != part['geometry'].get(k)}
            if changed:
                yield {'id': part['id'], **changed}
    except KeyError as exc:
        raise ValueError(f'linked chart is missing {exc}') from exc


def linked_edits(objects, changes):
    links = {obj['id']: obj['binding'] for obj in objects if 'binding' in obj}
    updates = updates_for(changes, links)
    if not updates:
        return
    check_plot_updates(updates, (o['plot_dataset'] for o in objects if 'plot_dataset' in o))
    for entry, ident, label in linked_entries(objects):
        if entry in updates and updates[entry] != label:
            yield dict(id=ident, label=updates[entry])
    groups, parts = {}, defaultdict(dict)
    changed = {entry[0] for entry in updates}
    for obj in objects:
        link = obj.get('binding', {})
        if link.get('dataset') not in changed:
            continue
        if 'part' in link:
            parts[obj['parent']][link['part']] = obj
        elif link['role'] == 'chart':
            groups[obj['id']] = obj
    for ident, group in groups.items():
        yield from _layout(group, parts[ident], updates)


def _expected(role, count):
    if role == 'chart':
        return {f'{field}-{i}' for field in ('label', 'value', 'bar') for i in range(count)} | {'axes'}
    return {f'r{r}c{c}' for r in range(count+1) for c in range(2)}


def bind_parts(ident, cells, spec):
    """Use stable generated part IDs only when explicit re-binding is requested."""
    link = parse_binding(spec)
    yield ident, link
    if link['role'] in ('value', 'label'):
        return
    if not ident.startswith('n-'):
        raise ValueError('bind requires an original FigurePress group ID')
    names = _expected(link['role'], link['count'])
    if link['role'] == 'chart' and 'p-title-'+ident[2:] in cells:
        names.add('title')
    actual = {key[2:-len(ident[2:])-1] for key, (_, cell) in cells.items()
              if cell.get('parent') == ident and key.startswith('p-') and key.endswith('-'+ident[2:])}
    if actual != names:
        raise ValueError(f'{ident}: binding count does not match generated components: {sorted(actual ^ names)}')
    for name in sorted(names):
        part = f'p-{name}-{ident[2:]}'
        if part not in cells or cells[part][1].get('parent') != ident:
            raise ValueError(f'cannot restore binding without {part}')
        yield part, dict(link, part=name)


def audit_data(objects):
    """Check completeness and the visible, scaled bar geometry as well as labels."""
    entries = list(linked_entries(objects.values()))
    # A differing value already explains bar geometry derived from that value.
    disputed = {entry[0] for entry, _ in disagreements(entries)}
    parts, unchecked = defaultdict(dict), {}
    links = {i: o['binding'] for i, o in objects.items() if 'binding' in o and 'part' not in o['binding']}
    errors = count_errors(links)
    for obj in objects.values():
        if 'plot_dataset' in obj:
            unchecked[obj['id']] = plot_notice(obj['plot_dataset'])
        link = obj.get('binding', {})
        if 'part' in link:
            members = parts[obj['parent']]
            if link['part'] in members:
                errors[obj['id']] = f"Duplicate bound component {link['part']}"
            members[link['part']] = obj
        elif not link and obj['parent'] in links and obj['id'].startswith('p-'):
            errors[obj['id']] = 'Generated component lacks its binding'
        elif not link and obj['id'].startswith(('p-bar-0-', 'p-r1c0-')):
            unchecked[obj['parent']] = 'Generated data group lacks binding information.'
    for parent in parts:
        if not objects.get(parent, {}).get('binding'):
            errors[parent] = 'Missing group binding'
    for ident, group in objects.items():
        link = group.get('binding', {})
        role = link.get('role')
        if role not in ('chart', 'table') or 'part' in link:
            continue
        members = parts[ident]
        expected = _expected(role, link['count'])
        missing = expected - members.keys()
        extra = members.keys() - expected - ({'title'} if role == 'chart' else set())
        if missing or extra:
            errors[ident] = f'Missing bound components: {sorted(missing)}, extra: {sorted(extra)}'
        elif any(any(m['binding'][k] != link[k] for k in ('dataset', 'count')) for m in members.values()):
            errors[ident] = 'Inconsistent component binding'
        elif role == 'chart':
            try:
                for change in _layout(group, members, {}):
                    obj = objects[change['id']]
                    part, geo = obj['binding']['part'], obj['geometry']
                    if not part.startswith(('bar-', 'label-', 'value-')):
                        continue
                    # Compare local slot centres. Moving the whole group is harmless.
                    centre = geo['x'] + geo['w']/2
                    expected_x = change.get('x', geo['x']) + change.get('w', geo['w'])/2
                    if abs(centre - expected_x) > 0.5:
                        errors[obj['id']] = f'{part} is outside its category position'
                    elif link['dataset'] not in disputed and part.startswith(('bar-', 'value-')) and any(
                            abs(change[k]-geo[k]) > 0.5 for k in ('y', 'h') if k in change):
                        errors[obj['id']] = 'Bar height, baseline or value label differs from the chart values'
            except (KeyError, ValueError) as exc:
                errors[ident] = str(exc)
    return dict(data=entries, data_errors=errors, data_unchecked=unchecked)
