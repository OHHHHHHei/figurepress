"""Build editable scene JSON from one native page without rasterizing it."""

from collections import defaultdict
from pathlib import Path
from zipfile import BadZipFile

from data_bindings import comparable, datasets, key
from scene import BOXES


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
            # Native editors can emit explicit solid outlines even for plain labels.
            if item.get('dashed') is False:
                del item['dashed']
            if item['kind'] == 'group' and item.get('rotation'):
                raise ValueError('rotated native group')
            item['id'] = name
            for field in ('stack', 'role'):
                if obj.get(field):
                    item[field] = obj[field]
            if obj.get('plot_dataset') and item['kind'] == 'line':
                item['plotDataset'] = obj['plot_dataset']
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

    def _resolve_dataset(self, name, count, original):
        # A manual edit may affect only one of several copies of a shared
        # value. With a known base, one distinct new value is unambiguous.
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
        return data

    @staticmethod
    def _local_name(name, prefix):
        if not name.startswith(prefix):
            raise ValueError(f'{name!r} is outside its native group')
        return name[len(prefix):]

    def _local_items(self, failed):
        """Resolve parent groups before children, even when cells are out of order."""
        known = set(self.names.values())
        children = defaultdict(list)
        for ident, (parent, _) in self.objects.items():
            # draw.io layer IDs are not shapes and act as page roots.
            children[parent if parent in known else None].append(ident)

        accepted = {}

        def visit(parent, prefix):
            for ident in children.pop(parent, []):
                item = self.objects[ident][1].copy()
                if item.get('dataset') in failed:
                    self.problem(ident, failed[item['dataset']])
                    continue
                full_name = item['id']
                try:
                    for field in ('id', 'stack'):
                        if field in item:
                            item[field] = self._local_name(item[field], prefix)
                except ValueError as exc:
                    self.problem(ident, exc)
                    continue
                accepted[ident] = prefix, item
                if item['kind'] == 'group':
                    visit(ident, full_name + '-')

        visit(None, '')
        for parent, orphans in children.items():
            for ident in orphans:
                self.problem(ident, f'Unavailable parent group {parent!r}')
        return accepted

    def _assemble(self, failed):
        # Resolve terminals only after all supported boxes are known.
        accepted = self._local_items(failed)
        boxes = {ident: prefix + item['id'] for ident, (prefix, item) in accepted.items()
                 if item['kind'] in BOXES}
        for ident, (prefix, item) in accepted.items():
            try:
                for field in ('from', 'to'):
                    if field in item:
                        target = item[field]
                        if target not in boxes:
                            raise ValueError(f'Unavailable {field} endpoint {target!r}')
                        item[field] = self._local_name(boxes[target], prefix)
            except ValueError as exc:
                self.problem(ident, exc)
                continue
            parent = self.objects[ident][0]
            group = accepted[parent][1] if parent in accepted else self.scene
            group['items'].append(item)

    def _prune_empty_groups(self, group):
        for item in group['items']:
            if item['kind'] == 'group':
                self._prune_empty_groups(item)
        group['items'] = [item for item in group['items'] if item['kind'] != 'group' or item['items']]

    def finish(self, original, partial=False):
        if self.issues and not partial:
            return None, self.issues
        original = datasets(original)
        failed = {}
        for name, count in self.counts.items():
            try:
                data = self._resolve_dataset(name, count, original)
                self.scene.setdefault('datasets', {})[name] = data
            except ValueError as exc:
                failed[name] = str(exc)
        self._assemble(failed)
        self._prune_empty_groups(self.scene)
        if not self.scene['items'] and not self.issues:
            self.problem('page', 'No editable objects on this page')
        if not self.scene['items'] or (self.issues and not partial):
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
