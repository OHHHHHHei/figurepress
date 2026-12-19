"""Keep generated draw.io chart groups and their bound table/text cells in sync."""

from collections import defaultdict
import json
import re
from urllib.parse import unquote

from data_bindings import key, updates_for
from vector_export import chart_parts


def metadata(style):
    result = {}
    if 'fpStack' in style:
        result['stack'] = unquote(style['fpStack'])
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
    links = {obj['id']: obj['binding'] for obj in objects}
    updates = updates_for(changes, links)
    if not updates:
        return
    for entry, ident, label in linked_entries(objects):
        if entry in updates and updates[entry] != label:
            yield dict(id=ident, label=updates[entry])
    groups, parts = {}, defaultdict(dict)
    changed = {entry[0] for entry in updates}
    for obj in objects:
        link = obj['binding']
        if link['dataset'] not in changed:
            continue
        if 'part' in link:
            parts[obj['parent']][link['part']] = obj
        elif link['role'] == 'chart':
            groups[obj['id']] = obj
    for ident, group in groups.items():
        yield from _layout(group, parts[ident], updates)
