"""Translate supported DrawingML objects to native FigurePress scene fields."""

from base64 import b64encode

from data_bindings import comparable
from native_scene import NativePage, line_fields
from pptx_charts import chart_data, part_target
from pptx_format import paint_style, read_text
import pptx_read as pptx
from pptx_routes import binding, read_path
from xml_text import child, tag
import vector_path


def _table(el, obj):
    table = pptx.get_table(el)
    style = None
    for row in pptx.rows(table):
        for cell in row:
            if any(k in cell.attrib for k in ('rowSpan', 'gridSpan', 'hMerge', 'vMerge')):
                raise ValueError('merged table cells')
            text, font = read_text(child(cell, 'txBody'))
            current = {**paint_style(child(cell, 'tcPr'), 'lnL'), **font}
            if 'runs' in text or (style is not None and current != style):
                raise ValueError('mixed table cell styles')
            style = current
    return dict(kind='table', rows=obj['rows'], **(style or {}))


def _chart(deck, part, el, obj):
    data, _ = chart_data(deck, part, el, obj['id'], include_style=True)
    book = data.pop('workbook', None)
    if book:
        for field in ('label', 'value'):
            entry = (obj['id'], 1, field)
            if any(comparable(entry, a) != comparable(entry, b)
                   for a, b in zip(book[field+'s'], data[field+'s'])):
                raise ValueError('chart cache and workbook disagree')
    data['values'] = [float(v) for v in data['values']]
    return dict(kind='chart', **data)


def _vector_drawing(el, box):
    paths = child(el, 'spPr', 'custGeom', 'pathLst')
    if paths is None or len(paths) != 1 or box.get('rotation'):
        raise ValueError('expected a single unrotated numeric path')
    path = paths[0]
    width, height = float(path.attrib['w']), float(path.attrib['h'])
    if width <= 0 or height <= 0:
        raise ValueError('invalid path extent')
    codes = {name: op for op, name in vector_path.DRAWINGML.items()}
    ops = []
    for step in path:
        op = codes[tag(step)]
        if len(step) != vector_path.ARITY[op]:
            raise ValueError('invalid vertex count')
        points = [(box['x'] + float(pt.attrib['x'])*box['w']/width,
                   box['y'] + float(pt.attrib['y'])*box['h']/height) for pt in step]
        ops.append((op, points))
    return vector_path.serialize(ops)


def _path(el, obj, shapes):
    style = obj['style']
    geo = obj['geometry']
    if obj['kind'] == 'line':
        ends = pptx.points(el)
        if not ends:
            raise ValueError('unsupported connector geometry')
        path = {k+'Point': list(v) for k, v in ends.items()}
    else:
        path = read_path(el, geo, include_polygons=True)
        if obj.get('scene_kind') == 'path' or not path:
            if style.get('arrow') or obj.get('label'):
                raise ValueError('unsupported custom path with arrowhead or label')
            return vector_path.native_path(_vector_drawing(el, geo), style)
        if 'points' in path:
            return dict(kind='polyline', **style, **path)
    meta = binding(el)
    if meta is not None and meta.get('bus'):
        obj['bus'] = meta.get('bus')
    fields = line_fields(obj, path)
    for end, key in [('source', 'from'), ('target', 'to')]:
        if key not in fields:
            continue
        if meta is not None and meta.get(end+'Side'):
            fields[key+'Side'] = meta.get(end+'Side')
            if meta.get(end+'Offset'):
                fields[key+'Offset'] = float(meta.get(end+'Offset'))
        elif end+'Site' in obj:
            site = obj[end+'Site']
            if pptx.kind(shapes[obj[end]][0]) == 'ellipse':
                if site % 2:
                    raise ValueError('diagonal ellipse connection site')
                site //= 2
            fields[key+'Side'] = ('top', 'left', 'bottom', 'right')[site]
    return {**style, **fields}


def _item(deck, part, shapes, obj):
    el = shapes[obj['id']][0]
    geo, kind = obj['geometry'], obj['kind']
    if kind != 'line' and (geo.get('flipH') or geo.get('flipV')):
        raise ValueError('mirrored shape')
    if kind in ('line', 'freeform'):
        return _path(el, obj, shapes)
    box = {k: geo[k] for k in 'xywh'}
    if geo.get('rotation'):
        box['rotation'] = geo['rotation'] % 360
    if kind == 'group':
        tr = pptx.transform(el)
        origin, extent = child(tr, 'chOff'), child(tr, 'chExt')
        if extent is not None and any(extent.get(k) != child(tr, 'ext').get(k) for k in ('cx', 'cy')):
            raise ValueError('scaled group')
        origin_px = [int(origin.get(k))/9525 if origin is not None else 0 for k in 'xy']
        item = dict(kind='group', x=geo['x']-origin_px[0], y=geo['y']-origin_px[1], native=True, items=[])
        if geo.get('rotation'):
            item['rotation'] = geo['rotation'] % 360
        return item
    if kind == 'table':
        return {**box, **_table(el, obj)}
    if kind == 'chart':
        return {**box, **_chart(deck, part, el, obj)}
    if kind == 'image':
        data = deck.read(part_target(deck, part, child(el, 'blipFill', 'blip')))
        mime = 'png' if data.startswith(b'\x89PNG') else 'jpeg'
        return dict(box, kind=kind, src=f'data:image/{mime};base64,'+b64encode(data).decode(), **obj['style'])
    if kind not in ('text', 'rect', 'roundRect', 'ellipse', 'diamond'):
        raise ValueError(f'unsupported shape {kind}')
    if kind == 'roundRect':
        adjust = child(el, 'spPr', 'prstGeom', 'avLst', 'gd')
        if adjust is not None and adjust.get('name') == 'adj' and adjust.get('fmla', '').startswith('val '):
            fraction = float(adjust.get('fmla')[4:]) / 100000
            box['radius'] = min(box['w'], box['h']) * max(0, min(fraction, 0.5))
    label = {'runs': obj['runs']} if 'runs' in obj else {'text': obj.get('label', '')}
    return dict(box, kind=kind, **label, **obj['style'])


def read_slide(source, slide):
    with pptx.presentation(source) as (deck, paths, size):
        part = pptx.slide_path(paths, slide)
        root = pptx.read_part(deck, part)
        if size is None:
            raise ValueError('missing slide size')
        background = paint_style(child(root, 'cSld', 'bg', 'bgPr')).get('fill', '#FFFFFF')
        page = NativePage(int(size.get('cx'))/9525, int(size.get('cy'))/9525, background)
        shapes = pptx.index_shapes(root)
        for ident, args in shapes.items():
            obj = pptx.describe(ident, *args)
            page.add(obj, lambda: _item(deck, part, shapes, obj))
        return page
