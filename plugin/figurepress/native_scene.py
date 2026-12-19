"""Build editable scene JSON from one native page without rasterizing it."""

from collections import defaultdict
from pathlib import Path
from zipfile import BadZipFile

from data_bindings import comparable, datasets, key


def line_fields(obj, geometry):
    """Keep references in native IDs until every shape on the page is known."""
    fields = {}
    for end, name, n in [('source', 'from', '1'), ('target', 'to', '2')]:
        if end in obj:
            fields[name] = obj[end]
        else:
            fields['x'+n], fields['y'+n] = geometry[end+'Point']
    if obj.get('route'):
        fields['route'] = obj['route']
    elif 'control' in geometry:
        fields['control'] = geometry['control']
    elif geometry.get('via'):
        fields['via'] = geometry['via']
    if obj.get('bus'):
        fields['bus'] = obj['bus']
    if obj.get('scene_kind') == 'polyline' and not {'from', 'to', 'control'} & fields.keys():
        return dict(kind='polyline', points=[geometry['sourcePoint'], *geometry.get('via', []),
                                             geometry['targetPoint']])
    return dict(kind='line', **fields)


class NativePage:
    """Resolve native references, group-local names and shared dataset copies once."""

    def __init__(self, width, height, background):
        self.scene = dict(width=width, height=height, background=background, items=[])
        self.issues = []
        self.objects = {}
        self.names = {}
        self.counts = {}
        self.copies = defaultdict(list)

    def problem(self, ident, reason):
        self.issues.append(dict(id=ident, reason=str(reason)))

    def add(self, obj, read_item):
        ident = obj['id']
        name = obj.get('scene_id', ident)
        if not name or name in self.names:
            self.problem(ident, f'Ambiguous scene ID {name!r}, also used by {self.names.get(name)}')
            return
        self.names[name] = ident
        try:
            item = read_item()
            item['id'] = name
            if obj.get('stack'):
                item['stack'] = obj['stack']
            if obj.get('binding'):
                self._collect(item, obj['binding'])
            self.objects[ident] = obj.get('parent'), item
        except (KeyError, ValueError, BadZipFile, IndexError) as exc:
            self.problem(ident, f'Cannot import {name}: {exc}')

    def _collect(self, item, link):
        name, count = link['dataset'], link['count']
        if self.counts.setdefault(name, count) != count:
            raise ValueError(f'inconsistent row counts for {name}')
        item['dataset'] = name
        if link['role'] in ('label', 'value'):
            item.update(index=link['index'], field=link['role'])
            self.copies[key(link)].append(item.pop('text'))
            return
        if item['kind'] == 'table':
            headers, *rows = item.pop('rows')
            item['headers'] = headers
        else:
            rows = list(zip(item.pop('labels'), item.pop('values')))
        if len(rows) != count or any(len(row) != 2 for row in rows):
            raise ValueError(f'{name} requires {count} label/value pairs')
        for index, (label, value) in enumerate(rows, 1):
            self.copies[key(link, index, 'label')].append(label)
            self.copies[key(link, index, 'value')].append(str(value))

    def _resolve_data(self, original):
        # A manual edit may affect only one of several copies of a shared
        # value. With a known base, one distinct new value is unambiguous.
        for name, count in self.counts.items():
            data = dict(labels=[], values=[])
            for index in range(1, count+1):
                for column, field in enumerate(('label', 'value')):
                    entry = name, index, field
                    values = {comparable(entry, text) for text in self.copies[entry]}
                    if index <= len(original.get(name, [])):
                        old = comparable(entry, str(original[name][index-1][column]))
                        if len(values) != 1:
                            values.discard(old)
                        if not values:
                            values.add(old)
                    if len(values) != 1:
                        raise ValueError(f'{name}[{index}].{field}: missing or conflicting copies {self.copies[entry]}')
                    value = values.pop()
                    if field == 'value':
                        value = int(value) if value == int(value) else float(value)
                    data[field+'s'].append(value)
            self.scene.setdefault('datasets', {})[name] = data

    def finish(self, original, partial=False):
        if self.issues and not partial:
            return None, self.issues
        try:
            self._resolve_data(datasets(original))
            names = {key: item['id'] for key, (_, item) in self.objects.items()}
            for ident, (parent, item) in self.objects.items():
                group = self.objects[parent][1] if parent in self.objects else self.scene
                prefix = group['id']+'-' if 'id' in group else ''
                for field in ('from', 'to'):
                    if field in item:
                        item[field] = names[item[field]]
                for field in ('id', 'from', 'to', 'stack'):
                    if field in item:
                        if not item[field].startswith(prefix):
                            raise ValueError(f'{field} {item[field]!r} is outside its native group')
                        item[field] = item[field][len(prefix):]
                group['items'].append(item)
        except (KeyError, ValueError) as exc:
            self.problem('page', exc)
        if self.issues and not partial:
            return None, self.issues
        return self.scene, self.issues


def read_native(source, *, page=None, slide=1, datasets=None, partial=False):
    path = Path(source).expanduser().resolve()
    if path.suffix.lower() == '.drawio':
        from drawio_import import read_diagram
        native = read_diagram(path, page)
    elif path.suffix.lower() == '.pptx' and page is None:
        from pptx_import import read_slide
        native = read_slide(path, slide)
    else:
        raise ValueError('use page with .drawio or slide with .pptx')
    return native.finish(datasets or {}, partial=partial)


def native_page_names(source):
    """Return stable page names for draw.io and positional names for PPTX."""
    path = Path(source).expanduser().resolve()
    if path.suffix.lower() == '.drawio':
        import drawio_read
        _, _, _, names, _ = drawio_read.read_page(path, None)
        return list(names)
    if path.suffix.lower() == '.pptx':
        import pptx_read
        with pptx_read.presentation(path) as (_, paths, _):
            return list(range(1, len(paths) + 1))
    raise ValueError('expected .drawio or .pptx')


def native_page_count(source):
    return len(native_page_names(source))
