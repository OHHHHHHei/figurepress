"""PowerPoint part lookup, object geometry and read-only inspection."""

from contextlib import contextmanager
from pathlib import Path
import posixpath
from urllib.parse import unquote
from zipfile import BadZipFile, ZipFile

from groups import Frame
from pptx_charts import chart_data
from pptx_data import metadata
from pptx_format import paint_style, plain_text, read_text
from pptx_routes import binding, read_path
from selection import select
from xml_text import child, parse_xml, tag


GEOMETRY = {'x': ('off', 'x'), 'y': ('off', 'y'), 'w': ('ext', 'cx'), 'h': ('ext', 'cy')}
ENDS = {'source': 'stCxn', 'target': 'endCxn'}
_KINDS = {'sp': 'shape', 'cxnSp': 'line', 'grpSp': 'group', 'pic': 'image', 'graphicFrame': 'frame'}


def read_part(deck, path):
    try:
        return parse_xml(deck.read(path))
    except KeyError as exc:
        raise ValueError(f'missing PowerPoint part {path}') from exc


@contextmanager
def presentation(source):
    # The presentation relationships determine slide order, including after a manual reorder.
    if source.suffix.lower() != '.pptx':
        raise ValueError('source must be a .pptx file')
    try:
        with ZipFile(source) as deck:
            pres = read_part(deck, 'ppt/presentation.xml')
            rels = read_part(deck, 'ppt/_rels/presentation.xml.rels')
            paths = {rel.get('Id'): posixpath.normpath(posixpath.join('ppt', unquote(rel.get('Target', '')))).lstrip('/')
                     for rel in rels if rel.get('Type', '').endswith('/slide')}
            slide_ids = child(pres, 'sldIdLst')
            if slide_ids is None:
                raise ValueError('presentation has no slides')
            slides = []
            for el in slide_ids:
                if tag(el) == 'sldId':
                    key = next((v for k, v in el.items() if k.endswith(':id')), None)
                    if key not in paths:
                        raise ValueError('missing slide relationship')
                    slides.append(paths[key])
            yield deck, slides, child(pres, 'sldSz')
    except BadZipFile as exc:
        raise ValueError('expected an unencrypted PPTX archive') from exc


def slide_path(slides, number):
    if type(number) is not int or not 1 <= number <= len(slides):
        raise ValueError(f'slide must be between 1 and {len(slides)}')
    return slides[number-1]


def index_shapes(slide):
    shapes = {}

    def walk(tree, parent=None):
        for el in tree:
            if tag(el) not in _KINDS:
                continue
            nv = next((n for n in el if tag(n).startswith('nv')), None)
            info = child(nv, 'cNvPr')
            ident = info.get('id') if info is not None else None
            if not ident or ident in shapes:
                raise ValueError('expected unique PowerPoint shape IDs within the slide')
            shapes[ident] = (el, parent, info.get('name', ''))
            if tag(el) == 'grpSp':
                walk(el, ident)

    tree = child(slide, 'cSld', 'spTree')
    if tree is None:
        raise ValueError('missing slide shape tree')
    walk(tree)
    return shapes


def transform(el):
    if tag(el) == 'graphicFrame':
        return child(el, 'xfrm')
    return child(el, 'grpSpPr' if tag(el) == 'grpSp' else 'spPr', 'xfrm')


def geometry(el):
    tr = transform(el)
    result = {}
    if tr is not None:
        for key, (name, attr) in GEOMETRY.items():
            prop = child(tr, name)
            if prop is not None and attr in prop.attrib:
                result[key] = int(prop.get(attr)) / 9525
        if 'rot' in tr.attrib:
            result['rotation'] = int(tr.get('rot')) / 60000
        for flag in ('flipH', 'flipV'):
            if tr.get(flag) in ('1', 'true'):
                result[flag] = True
    return result


def group_frames(shapes, before=None):
    """Map local coordinates through unrotated nested groups, optionally before a batch edit."""
    frames = {None: Frame()}
    for key, (el, parent, _) in shapes.items():
        if tag(el) != 'grpSp' or parent not in frames:
            continue
        geo = before[key] if before and key in before else geometry(el)
        if not GEOMETRY.keys() <= geo.keys():
            continue
        tr = transform(el)
        off, ext = child(tr, 'chOff'), child(tr, 'chExt')
        origin = (int(off.get('x'))/9525, int(off.get('y'))/9525) if off is not None else (0, 0)
        span = (int(ext.get('cx'))/9525, int(ext.get('cy'))/9525) if ext is not None else (0, 0)
        frames[key] = frames[parent].nested(geo, origin, span)
    return frames


def get_table(el):
    return child(el, 'graphic', 'graphicData', 'tbl')


def rows(table):
    return [[tc for tc in row if tag(tc) == 'tc'] for row in table if tag(row) == 'tr']


def kind(el):
    if tag(el) == 'graphicFrame':
        if get_table(el) is not None:
            return 'table'
        if child(el, 'graphic', 'graphicData', 'chart') is not None:
            return 'chart'
    if tag(el) == 'sp':
        nv = child(el, 'nvSpPr', 'cNvSpPr')
        if nv is not None and nv.get('txBox') in ('1', 'true'):
            return 'text'
        if child(el, 'spPr', 'custGeom') is not None:
            return 'freeform'
        preset = child(el, 'spPr', 'prstGeom')
        if preset is not None:
            return preset.get('prst', 'shape')
    return _KINDS[tag(el)]


def _summary(ident, el, parent, name):
    record = dict(id=ident, name=name, parent=parent)
    body = child(el, 'txBody')
    if body is not None:
        record['label'] = plain_text(body)
    if tag(el) == 'graphicFrame':
        table = get_table(el)
        if table is not None:
            record['rows'] = [[plain_text(child(tc, 'txBody')) for tc in row] for row in rows(table)]
    return record


def describe(ident, el, parent, name):
    style = paint_style(child(el, 'spPr'))
    result = dict(id=ident, name=name, parent=parent, kind=kind(el), geometry=geometry(el), style=style, **metadata(el))
    if name:
        result.setdefault('scene_id', name)
    body = child(el, 'txBody')
    if body is not None:
        text, font = read_text(body)
        result.update(text)
        style.update(font)
    table = get_table(el)
    if table is not None:
        result['rows'] = [[plain_text(child(tc, 'txBody')) for tc in row] for row in rows(table)]
    if result['kind'] == 'freeform':
        route = read_path(el, result['geometry'])
        if route:
            result['geometry'].update(route)
            links = binding(el)
            if links is not None:
                if links.get('auto'):
                    result['route'] = links.get('auto')
                result.update({k: links.get(k) for k in ('source', 'target') if links.get(k)})
    for end, name in ENDS.items():
        ref = child(el, 'nvCxnSpPr', 'cNvCxnSpPr', name)
        if ref is not None:
            result[end] = ref.get('id')
            result[end+'Site'] = int(ref.get('idx', '0'))
    return result


def points(line):
    box = geometry(line)
    preset = child(line, 'spPr', 'prstGeom')
    if (preset is None or preset.get('prst') not in ('line', 'straightConnector1')
            or not GEOMETRY.keys() <= box.keys() or box.get('rotation')):
        return None
    x, y, w, h = (box[k] for k in GEOMETRY)
    a, b = (x+w, x) if box.get('flipH') else (x, x+w)
    c, d = (y+h, y) if box.get('flipV') else (y, y+h)
    return {'source': (a, c), 'target': (b, d)}


def inspect_pptx(source, slide=1, ids=None, *, query=None, fields=None, compact=False):
    source = Path(source).expanduser().resolve()
    with presentation(source) as (deck, paths, size):
        part = slide_path(paths, slide)
        shapes = index_shapes(read_part(deck, part))

        def describe_with_data(ident, el, parent, name):
            result = describe(ident, el, parent, name)
            if result['kind'] == 'chart' and (not fields or 'data' in fields):
                try:
                    result['data'], _ = chart_data(deck, part, el, ident)
                except (ValueError, BadZipFile, KeyError) as exc:
                    result['data'] = {'unavailable': str(exc)}
            return result

        selected = select(shapes, describe_with_data, 'shapes', summary=_summary,
                          ids=ids, query=query, fields=fields, compact=compact)
        result = dict(source=str(source), slide=slide, slide_count=len(paths), **selected)
        if size is not None:
            result.update(width=int(size.get('cx')) / 9525, height=int(size.get('cy')) / 9525)
        return result
