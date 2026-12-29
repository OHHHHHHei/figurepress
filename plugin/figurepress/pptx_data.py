"""Read and update FigurePress links without replacing chart or workbook formatting."""

from xml.etree import ElementTree as ET
from zipfile import BadZipFile

from data_bindings import check_plot_updates, count_errors, key, parse_binding, plot_notice, updates_for
from pptx_charts import chart_data
from pptx_export import OBJECT_URI
from pptx_format import plain_text, set_text
from xml_text import child, tag


def metadata(el):
    nv = next((n for n in el if tag(n).startswith('nv')), None)
    extensions = child(nv, 'cNvPr', 'extLst')
    if extensions is None:
        return {}
    for ext in extensions:
        if ext.get('uri') != OBJECT_URI:
            continue
        obj = child(ext, 'object')
        attrs = {k: v for k, v in obj.items() if not k.startswith('xmlns')}
        names = {'stack': 'stack', 'sceneId': 'scene_id', 'sceneKind': 'scene_kind',
                 'figureRole': 'role', 'plotDataset': 'plot_dataset'}
        result = {key: attrs.pop(name) for name, key in names.items() if name in attrs}
        if 'dataset' in attrs:
            for name in ('index', 'count'):
                if name in attrs:
                    attrs[name] = int(attrs[name])
            result['binding'] = attrs
        return result
    return {}


def bind(el, spec):
    link = parse_binding(spec)
    previous = metadata(el)
    if 'scene_id' in previous:
        link['sceneId'] = previous['scene_id']
    if 'stack' in previous:
        link['stack'] = previous['stack']
    if 'role' in previous:
        link['figureRole'] = previous['role']
    role = link['role']
    target = {'chart': 'chart', 'table': 'tbl'}.get(role)
    if target:
        if child(el, 'graphic', 'graphicData', target) is None:
            raise ValueError(f'bind requires a native {role}')
    elif child(el, 'txBody') is None:
        raise ValueError('bind requires a text shape')
    nv = next(n for n in el if tag(n).startswith('nv'))
    info = child(nv, 'cNvPr')
    extensions = child(info, 'extLst')
    if extensions is None:
        extensions = ET.SubElement(info, 'a:extLst')
    for ext in list(extensions):
        if ext.get('uri') == OBJECT_URI:
            extensions.remove(ext)
    ext = ET.SubElement(extensions, 'a:ext', uri=OBJECT_URI)
    ET.SubElement(ext, 'fp:object', {'xmlns:fp': OBJECT_URI, **{k: str(v) for k, v in link.items()}})


def _bodies(el, link):
    if link['role'] == 'table':
        table = child(el, 'graphic', 'graphicData', 'tbl')
        if table is None:
            raise ValueError('missing linked table')
        rows = [row for row in table if tag(row) == 'tr']
        if len(rows) != link['count'] + 1:
            raise ValueError('linked table row count changed')
        for i, row in enumerate(rows[1:], 1):
            cells = [cell for cell in row if tag(cell) == 'tc']
            if len(cells) != 2:
                raise ValueError('linked table requires two columns')
            for field, cell in zip(('label', 'value'), cells):
                yield key(link, i, field), child(cell, 'txBody')
    else:
        yield key(link), child(el, 'txBody')


def _links(shapes):
    links, plots = {}, {}
    for ident, (el, _, _) in shapes.items():
        meta = metadata(el)
        if 'binding' in meta:
            links[ident] = meta['binding']
        if 'plot_dataset' in meta:
            plots[ident] = meta['plot_dataset']
    return links, plots


def audit_data(deck, part, shapes):
    entries = []
    links, plots = _links(shapes)
    unchecked = {i: plot_notice(name) for i, name in plots.items()}
    errors = count_errors(links)
    for ident, (el, _, _) in shapes.items():
        link = links.get(ident)
        if not link:
            if tag(el) == 'graphicFrame' and any(child(el, 'graphic', 'graphicData', k) is not None
                                                  for k in ('tbl', 'chart')):
                unchecked[ident] = 'No data binding. Use bind only for a known shared dataset.'
            continue
        try:
            if link['role'] == 'chart':
                _, copies = chart_data(deck, part, el, ident, link)
                entries.extend(copies)
            else:
                entries.extend((entry, ident, plain_text(body)) for entry, body in _bodies(el, link))
        except (ValueError, KeyError, BadZipFile) as exc:
            errors[ident] = str(exc)
    return dict(data=entries, data_unchecked=unchecked, data_errors=errors)


def sync_data(deck, part, shapes, changes, replacements):
    """Stage chart parts alongside the edited slide for a single archive write."""
    links, plots = _links(shapes)
    updates = updates_for(changes, links)
    check_plot_updates(updates, plots.values())
    restoring = {edit['id'] for edit in changes if 'bind' in edit}
    names = {entry[0] for entry in updates} | {links[i]['dataset'] for i in restoring}
    for name in names:
        if len({link['count'] for link in links.values() if link['dataset'] == name}) != 1:
            raise ValueError(f'{name}: inconsistent binding row counts')
    changed = []
    for ident, link in links.items():
        if link['dataset'] not in names:
            continue
        el = shapes[ident][0]
        if link['role'] == 'chart':
            try:
                chart_data(deck, part, el, ident, link, updates, replacements, restore=ident in restoring)
            except (BadZipFile, KeyError) as exc:
                raise ValueError(f'cannot read the chart workbook for {ident}: {exc}') from exc
            changed.append(ident)
        else:
            for entry, body in _bodies(el, link):
                if entry in updates and plain_text(body) != updates[entry]:
                    set_text(body, {'label': updates[entry]}, {})
                    changed.append(ident)
    return changed
