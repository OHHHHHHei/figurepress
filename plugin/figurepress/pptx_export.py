"""Write a normalized FigurePress scene as one editable PowerPoint slide."""

from html import escape
from io import BytesIO
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

from groups import tree
import vector_path
from pptx_routes import extension
from scene import line_points


OBJECT_URI = 'urn:figurepress:object:1'
_OPENXML = 'http://schemas.openxmlformats.org/'
_P = _OPENXML + 'presentationml/2006/main'
_A = _OPENXML + 'drawingml/2006/main'
_C = _OPENXML + 'drawingml/2006/chart'
_S = _OPENXML + 'spreadsheetml/2006/main'
_R = _OPENXML + 'officeDocument/2006/relationships'
_PACKAGE = _OPENXML + 'package/2006/'
_NS = f'xmlns:p="{_P}" xmlns:a="{_A}" xmlns:r="{_R}"'
_MIME = 'application/vnd.openxmlformats-officedocument.'
_PRESENTATION = _MIME + 'presentationml.'
_SPREADSHEET = _MIME + 'spreadsheetml.'
_CHART_TYPE = _MIME + 'drawingml.chart+xml'


def _relationships(entries):
    records = ''.join(f'<Relationship Id="{ident}" Type="{_R}/{kind}" Target="{path}"/>'
                      for ident, kind, path in entries)
    return f'<Relationships xmlns="{_PACKAGE}relationships">{records}</Relationships>'


def _content_types(defaults, overrides):
    defaults = {'rels': 'application/vnd.openxmlformats-package.relationships+xml',
                'xml': 'application/xml', **defaults}
    default_xml = ''.join(f'<Default Extension="{ext}" ContentType="{ctype}"/>'
                          for ext, ctype in defaults.items())
    parts_xml = ''.join(f'<Override PartName="/{path}" ContentType="{ctype}"/>'
                        for path, ctype in overrides.items())
    return f'<Types xmlns="{_PACKAGE}content-types">{default_xml}{parts_xml}</Types>'


def _archive(parts):
    data = BytesIO()
    with ZipFile(data, 'w', compression=ZIP_DEFLATED, compresslevel=1) as archive:
        for path, content in parts.items():
            if path.endswith(('.png', '.jpeg', '.xlsx')):
                archive.writestr(path, content, compress_type=ZIP_STORED)
            else:
                archive.writestr(path, content)
    return data.getvalue()


def _emu(px):
    return round(px * 9525)


def _transform(x, y, w, h, *, tag='a:xfrm', flips='', rotation=0):
    angle = f' rot="{round(rotation * 60000)}"' if rotation else ''
    return (f'<{tag}{flips}{angle}><a:off x="{_emu(x)}" y="{_emu(y)}"/>'
            f'<a:ext cx="{_emu(w)}" cy="{_emu(h)}"/></{tag}>')


def _box(item, tag='a:xfrm'):
    return _transform(item['x'], item['y'], item['w'], item['h'], tag=tag,
                      rotation=item.get('rotation', 0))


def _fill(color):
    if color == 'none':
        return '<a:noFill/>'
    return f'<a:solidFill><a:srgbClr val="{color[1:].upper()}"/></a:solidFill>'


def _line_style(item, *, arrow=False, tag='a:ln'):
    width = _emu(item['strokeWidth'])
    if item['strokeWidth'] == 0 or item['stroke'] == 'none':
        return f'<{tag} w="{width}"><a:noFill/></{tag}>'
    tip = '<a:tailEnd type="triangle"/>' if arrow else ''
    dash = '<a:prstDash val="dash"/>' if item.get('dashed') else ''
    return f'<{tag} w="{width}">{_fill(item["stroke"])}{dash}{tip}</{tag}>'


def _font_size(px):
    size = round(px * 75)  # OOXML uses hundredths of a point.
    if not 100 <= size <= 400000:
        raise ValueError('PPTX fontSize must represent 1 to 4000 points (4/3 to 5333.33 px)')
    return size


_BASELINES = {'super': 30000, 'sub': -25000}


def _font(item, tag='a:rPr', run=None):
    family = escape(item['fontFamily'])
    face = ''.join(f'<a:{script} typeface="{family}"/>' for script in ('latin', 'ea', 'cs'))
    size = _font_size(item['fontSize'])
    italic = item.get('italic') if run is None else run['italic']
    attrs = ' i="1"' if italic else ''
    if run is not None and 'script' in run:
        # DrawingML applies its own script-size reduction when baseline is set.
        baseline = _BASELINES[run['script']]
        attrs += f' baseline="{baseline}"'
    return f'<{tag} sz="{size}" b="{int(item["bold"])}"{attrs}>{_fill(item["textColor"])}{face}</{tag}>'


def _paragraphs(text, item):
    align = {'left': 'l', 'center': 'ctr', 'right': 'r'}[item['align']]
    if 'runs' in item:
        runs = ''.join(f'<a:r>{_font(item, run=run)}<a:t>{escape(run["text"])}</a:t></a:r>' for run in item['runs'])
        return f'<a:p><a:pPr algn="{align}"/>{runs}</a:p>'
    font = _font(item)
    return ''.join(f'<a:p><a:pPr algn="{align}"/><a:r>{font}<a:t>{escape(line)}</a:t></a:r></a:p>'
                   for line in text.split('\n'))


def _text_body(text, item, tag='p:txBody'):
    side = _emu(4) if tag == 'p:txBody' and item['align'] != 'center' else 0
    return (f'<{tag}><a:bodyPr wrap="none" lIns="{side}" tIns="0" rIns="{side}" bIns="0" anchor="ctr"/>'
            f'<a:lstStyle/>{_paragraphs(text, item)}</{tag}>')


def _object_extension(item):
    attrs = dict(item.get('binding', {}))
    if item.get('plotDataset'):
        attrs['plotDataset'] = item['plotDataset']
    if item['kind'] in ('path', 'polyline'):
        attrs['sceneKind'] = item['kind']
    if item.get('stack'):
        attrs['stack'] = item['stack']
    if item.get('role'):
        # A dataset binding already uses "role" for label/value/table/chart.
        attrs['figureRole'] = item['role']
    if not attrs:
        return ''
    encoded = ' '.join(f'{k}="{escape(str(v))}"' for k, v in attrs.items())
    return (f'<a:extLst><a:ext uri="{OBJECT_URI}"><fp:object xmlns:fp="{OBJECT_URI}" '
            f'{encoded}/></a:ext></a:extLst>')


def _nonvisual(ident, item):
    head = f'<p:cNvPr id="{ident}" name="{escape(item["id"])}"'
    extra = _object_extension(item)
    return head + f'>{extra}</p:cNvPr>'


def _shape(ident, item, geometry, transform, fill, extra=''):
    textbox = ' txBox="1"' if item['kind'] == 'text' else ''
    text = _text_body(item['text'], item) if item.get('text') or textbox else ''
    outline = _line_style(item, arrow=item.get('arrow', False))
    return (f'<p:sp><p:nvSpPr>{_nonvisual(ident, item)}<p:cNvSpPr{textbox}/><p:nvPr/></p:nvSpPr>'
            f'<p:spPr>{transform}{geometry}{_fill(fill)}{outline}{extra}</p:spPr>{text}</p:sp>')


def _preset(name):
    return f'<a:prstGeom prst="{name}"><a:avLst/></a:prstGeom>'


def _vector_shape(ident, item):
    xs, ys = zip(*vector_path.vertices(item['d']))
    left, top = min(xs), min(ys)
    w, h = max(xs)-left or 1, max(ys)-top or 1
    commands = []
    for op, points in vector_path.commands(item['d']):
        name = vector_path.DRAWINGML[op]
        coords = ''.join(f'<a:pt x="{_emu(x-left)}" y="{_emu(y-top)}"/>' for x, y in points)
        commands.append(f'<a:{name}>{coords}</a:{name}>')
    geom = (f'<a:custGeom><a:pathLst><a:path w="{_emu(w)}" h="{_emu(h)}">'
            f'{"".join(commands)}</a:path></a:pathLst></a:custGeom>')
    return _shape(ident, item, geom, _transform(left, top, w, h), item['fill'])


def _freeform(ident, item, identifiers):
    # Office importers can reroute a p:cxnSp to its terminals on open. A native
    # editable freeform preserves the explicit bends or Bézier geometry instead.
    pts = line_points(item) if item['kind'] == 'line' else item['points']
    xs, ys = zip(*pts)
    left, top = min(xs), min(ys)
    w, h = max(xs) - left, max(ys) - top
    positions = [f'<a:pt x="{_emu(x-left)}" y="{_emu(y-top)}"/>' for x, y in pts]
    commands = [f'<a:moveTo>{positions[0]}</a:moveTo>']
    if 'control' in item:
        commands.append(f'<a:quadBezTo>{positions[1]}{positions[2]}</a:quadBezTo>')
    else:
        commands.extend(f'<a:lnTo>{pt}</a:lnTo>' for pt in positions[1:])
    if item.get('closed'):
        commands.append('<a:close/>')
    geom = (f'<a:custGeom><a:pathLst><a:path w="{max(1, _emu(w))}" h="{max(1, _emu(h))}">'
            f'{"".join(commands)}</a:path></a:pathLst></a:custGeom>')
    fill = item['fill'] if item.get('closed') else 'none'
    return _shape(ident, item, geom, _transform(left, top, w, h), fill, extension(item, identifiers))


_CARDINAL = {'top': 0, 'left': 1, 'bottom': 2, 'right': 3}


def _connector(ident, item, identifiers):
    x1, x2 = item['x1'], item['x2']
    y1, y2 = item['y1'], item['y2']
    flips = (' flipH="1"' if x2 < x1 else '') + (' flipV="1"' if y2 < y1 else '')
    transform = _transform(min(x1, x2), min(y1, y2), abs(x2 - x1), abs(y2 - y1), flips=flips)
    ends = []
    for key, tag in (('from', 'stCxn'), ('to', 'endCxn')):
        if item.get(key) is not None:
            target, kind = identifiers[item[key]]
            side = _CARDINAL[item[key + 'Side']]
            # Ellipses include a diagonal site between each pair of cardinal sites.
            site = 2 * side if kind == 'ellipse' else side
            ends.append(f'<a:{tag} id="{target}" idx="{site}"/>')
    return (f'<p:cxnSp><p:nvCxnSpPr>{_nonvisual(ident, item)}'
            f'<p:cNvCxnSpPr>{"".join(ends)}</p:cNvCxnSpPr><p:nvPr/></p:nvCxnSpPr>'
            f'<p:spPr>{transform}{_preset("line")}{_line_style(item, arrow=item["arrow"])}</p:spPr></p:cxnSp>')


def _image(ident, item, rel):
    return (f'<p:pic><p:nvPicPr>{_nonvisual(ident, item)}<p:cNvPicPr/><p:nvPr/></p:nvPicPr>'
            f'<p:blipFill><a:blip r:embed="{rel}"/><a:stretch><a:fillRect/></a:stretch></p:blipFill>'
            f'<p:spPr>{_box(item)}{_preset("rect")}{_line_style(item)}</p:spPr></p:pic>')


def _graphic(ident, item, uri, data):
    return (f'<p:graphicFrame><p:nvGraphicFramePr>{_nonvisual(ident, item)}<p:cNvGraphicFramePr/>'
            f'<p:nvPr/></p:nvGraphicFramePr>{_box(item, "p:xfrm")}'
            f'<a:graphic><a:graphicData uri="{uri}">{data}</a:graphicData></a:graphic></p:graphicFrame>')


def _divisions(px, count):
    # Distribute the final fractional EMUs so grid and frame dimensions agree exactly.
    total = _emu(px)
    return [round(total*(i+1)/count) - round(total*i/count) for i in range(count)]


def _table(ident, item):
    rows = item['rows']
    grid = ''.join(f'<a:gridCol w="{w}"/>' for w in _divisions(item['w'], len(rows[0])))
    borders = ''.join(_line_style(item, tag=tag) for tag in ('a:lnL', 'a:lnR', 'a:lnT', 'a:lnB'))
    style = (f'<a:tcPr anchor="ctr" marL="38100" marR="38100" marT="0" marB="0">'
             f'{borders}{_fill(item["fill"])}</a:tcPr>')
    data = []
    for row, height in zip(rows, _divisions(item['h'], len(rows))):
        cells = ''.join(f'<a:tc>{_text_body(cell, item, "a:txBody")}{style}</a:tc>' for cell in row)
        data.append(f'<a:tr h="{height}">{cells}</a:tr>')
    return _graphic(ident, item, _A.replace('/main', '/table'),
                    f'<a:tbl><a:tblPr/><a:tblGrid>{grid}</a:tblGrid>{"".join(data)}</a:tbl>')


def _workbook(labels, values):
    def string_cell(address, text):
        return f'<c r="{address}" t="inlineStr"><is><t>{escape(text)}</t></is></c>'

    rows = [f'<row r="1">{string_cell("A1", "Category")}{string_cell("B1", "Value")}</row>']
    for i, (label, value) in enumerate(zip(labels, values), start=2):
        name = string_cell(f'A{i}', label)
        rows.append(f'<row r="{i}">{name}<c r="B{i}"><v>{value}</v></c></row>')
    return _archive({
        '[Content_Types].xml': _content_types({}, {
            'xl/workbook.xml': _SPREADSHEET + 'sheet.main+xml',
            'xl/worksheets/sheet1.xml': _SPREADSHEET + 'worksheet+xml',
        }),
        '_rels/.rels': _relationships([('rId1', 'officeDocument', 'xl/workbook.xml')]),
        'xl/workbook.xml': (f'<workbook xmlns="{_S}" xmlns:r="{_R}"><sheets>'
                            '<sheet name="Data" sheetId="1" r:id="rId1"/></sheets></workbook>'),
        'xl/_rels/workbook.xml.rels': _relationships([('rId1', 'worksheet', 'worksheets/sheet1.xml')]),
        'xl/worksheets/sheet1.xml': f'<worksheet xmlns="{_S}"><sheetData>{"".join(rows)}</sheetData></worksheet>',
    })


def _chart_ref(kind, column, values):
    points = ''.join(f'<c:pt idx="{i}"><c:v>{escape(str(value))}</c:v></c:pt>'
                     for i, value in enumerate(values))
    fmt = '<c:formatCode>General</c:formatCode>' if kind == 'num' else ''
    return (f'<c:{kind}Ref><c:f>Data!${column}$2:${column}${len(values)+1}</c:f>'
            f'<c:{kind}Cache>{fmt}<c:ptCount val="{len(values)}"/>{points}</c:{kind}Cache></c:{kind}Ref>')


def _bar_chart(item):
    empty_style = '<c:spPr><a:noFill/><a:ln><a:noFill/></a:ln></c:spPr>'
    title = '<c:autoTitleDeleted val="1"/>'
    if item['text']:
        rich = _text_body(item['text'], item, 'c:rich')
        title = f'<c:title><c:tx>{rich}</c:tx><c:overlay val="0"/></c:title><c:autoTitleDeleted val="0"/>'
    font = _font(item, 'a:defRPr')
    label_style = f'<c:txPr><a:bodyPr/><a:lstStyle/><a:p><a:pPr>{font}</a:pPr></a:p></c:txPr>'
    fmt = '<c:numFmt formatCode="General" sourceLinked="0"/>'
    marks = '<c:majorTickMark val="none"/><c:minorTickMark val="none"/>'
    outline = f'<c:spPr>{_line_style(item)}</c:spPr>'
    cats = _chart_ref('str', 'A', item['labels'])
    vals = _chart_ref('num', 'B', item['values'])
    return (f'<c:chartSpace xmlns:c="{_C}" xmlns:a="{_A}" xmlns:r="{_R}"><c:chart>{title}<c:plotArea>'
            '<c:barChart><c:barDir val="col"/><c:grouping val="clustered"/><c:varyColors val="0"/>'
            f'<c:ser><c:idx val="0"/><c:order val="0"/><c:tx><c:v>Value</c:v></c:tx>'
            f'<c:spPr>{_fill(item["fill"])}<a:ln><a:noFill/></a:ln></c:spPr>'
            f'<c:cat>{cats}</c:cat><c:val>{vals}</c:val></c:ser>'
            f'<c:dLbls>{fmt}{label_style}<c:dLblPos val="outEnd"/><c:showLegendKey val="0"/>'
            '<c:showVal val="1"/><c:showCatName val="0"/><c:showSerName val="0"/></c:dLbls>'
            '<c:gapWidth val="60"/><c:axId val="1"/><c:axId val="2"/></c:barChart>'
            '<c:catAx><c:axId val="1"/><c:scaling><c:orientation val="minMax"/></c:scaling>'
            f'<c:axPos val="b"/>{marks}<c:tickLblPos val="low"/>{outline}{label_style}'
            '<c:crossAx val="2"/><c:crosses val="autoZero"/><c:lblAlgn val="ctr"/></c:catAx>'
            '<c:valAx><c:axId val="2"/><c:scaling><c:orientation val="minMax"/><c:min val="0"/></c:scaling>'
            f'<c:axPos val="l"/>{marks}<c:tickLblPos val="none"/>{outline}'
            '<c:crossAx val="1"/><c:crosses val="autoZero"/><c:crossBetween val="between"/></c:valAx>'
            f'{empty_style}</c:plotArea><c:plotVisOnly val="1"/></c:chart>{empty_style}'
            '<c:externalData r:id="rId1"><c:autoUpdate val="0"/></c:externalData></c:chartSpace>')


def _theme():
    colors = dict(dk1='172B35', lt1='FFFFFF', dk2='305067', lt2='EAF2F5', accent1='328B91',
                  accent2='C0603A', accent3='B18A32', accent4='45678F', accent5='774F79',
                  accent6='577C58', hlink='006AC3', folHlink='7451A0')
    palette = ''.join(f'<a:{tag}><a:srgbClr val="{color}"/></a:{tag}>' for tag, color in colors.items())
    faces = '<a:latin typeface="Arial"/><a:ea typeface=""/><a:cs typeface=""/>'
    fill = '<a:solidFill><a:schemeClr val="phClr"/></a:solidFill>'
    lines = ''.join(f'<a:ln w="{w}">{fill}</a:ln>' for w in (9525, 19050, 28575))
    effects = '<a:effectStyle><a:effectLst/></a:effectStyle>' * 3
    return (f'<a:theme xmlns:a="{_A}" name="FigurePress"><a:themeElements>'
            f'<a:clrScheme name="FigurePress">{palette}</a:clrScheme><a:fontScheme name="FigurePress">'
            f'<a:majorFont>{faces}</a:majorFont><a:minorFont>{faces}</a:minorFont></a:fontScheme>'
            f'<a:fmtScheme name="FigurePress"><a:fillStyleLst>{fill*3}</a:fillStyleLst>'
            f'<a:lnStyleLst>{lines}</a:lnStyleLst><a:effectStyleLst>{effects}</a:effectStyleLst>'
            f'<a:bgFillStyleLst>{fill*3}</a:bgFillStyleLst></a:fmtScheme></a:themeElements></a:theme>')


_ROOT_GROUP = ('<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
               '<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/>'
               '<a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>')
_BLANK = f'<p:cSld name="Blank"><p:spTree>{_ROOT_GROUP}</p:spTree></p:cSld>'
_CLR_MAP = ('<p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" accent2="accent2" '
            'accent3="accent3" accent4="accent4" accent5="accent5" accent6="accent6" '
            'hlink="hlink" folHlink="folHlink"/>')
_CLR_INHERIT = '<p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr>'
_SLIDE = 'ppt/slides/slide1.xml'
_MASTER = 'ppt/slideMasters/slideMaster1.xml'
_LAYOUT = 'ppt/slideLayouts/slideLayout1.xml'
_THEME = 'ppt/theme/theme1.xml'
_PRES = 'ppt/presentation.xml'
_OVER = {_PRES: _PRESENTATION + 'presentation.main+xml', _SLIDE: _PRESENTATION + 'slide+xml',
         _MASTER: _PRESENTATION + 'slideMaster+xml', _LAYOUT: _PRESENTATION + 'slideLayout+xml',
         _THEME: _MIME + 'theme+xml'}
_STATIC = {
    '_rels/.rels': _relationships([('rId1', 'officeDocument', _PRES)]),
    'ppt/_rels/presentation.xml.rels': _relationships([('rId1', 'slideMaster', 'slideMasters/slideMaster1.xml'),
                                                        ('rId2', 'slide', 'slides/slide1.xml')]),
    _MASTER: (f'<p:sldMaster {_NS}>{_BLANK}{_CLR_MAP}<p:sldLayoutIdLst>'
              '<p:sldLayoutId id="2147483649" r:id="rId1"/></p:sldLayoutIdLst></p:sldMaster>'),
    'ppt/slideMasters/_rels/slideMaster1.xml.rels': _relationships([
        ('rId1', 'slideLayout', '../slideLayouts/slideLayout1.xml'), ('rId2', 'theme', '../theme/theme1.xml')]),
    _LAYOUT: f'<p:sldLayout {_NS} type="blank" preserve="1">{_BLANK}{_CLR_INHERIT}</p:sldLayout>',
    'ppt/slideLayouts/_rels/slideLayout1.xml.rels': _relationships([
        ('rId1', 'slideMaster', '../slideMasters/slideMaster1.xml')]),
    _THEME: _theme(),
}


def pptx_bytes(scene: dict) -> bytes:
    """Serialize every item once; IDs and z order follow the supplied scene."""
    w, h = scene['width'], scene['height']
    if not all(96 <= size <= 5376 for size in (w, h)):
        raise ValueError('PPTX slide width and height must be 96..5376 px (1..56 inches at 96 dpi)')
    parts = _STATIC.copy()
    overrides = _OVER.copy()
    defaults = {}
    rels = [('rId1', 'slideLayout', '../slideLayouts/slideLayout1.xml')]
    items = scene['items']
    identifiers = {item['id']: (i, item['kind']) for i, item in enumerate(items, start=2)}
    def write(item):
        kind = item['kind']
        if kind == 'group':
            ident = len(identifiers) + 2
            identifiers[item['id']] = ident, kind
            x, y, w, h = (_emu(item[k]) for k in ('x', 'y', 'w', 'h'))
            members = ''.join(write(member) for member in item['children'])
            return (f'<p:grpSp><p:nvGrpSpPr>{_nonvisual(ident, item)}<p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
                    f'<p:grpSpPr><a:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{w}" cy="{h}"/>'
                    f'<a:chOff x="0" y="0"/><a:chExt cx="{w}" cy="{h}"/></a:xfrm></p:grpSpPr>{members}</p:grpSp>')
        ident = identifiers[item['id']][0]
        if kind in ('rect', 'roundRect', 'ellipse', 'diamond', 'text'):
            preset = 'rect' if kind == 'text' else kind
            geometry = _preset(preset)
            if 'radius' in item:
                adjustment = round(100000 * item['radius'] / min(item['w'], item['h']))
                geometry = (f'<a:prstGeom prst="roundRect"><a:avLst><a:gd name="adj" '
                            f'fmla="val {adjustment}"/></a:avLst></a:prstGeom>')
            shape = _shape(ident, item, geometry, _box(item), item['fill'])
        elif kind == 'path':
            shape = _vector_shape(ident, item)
        elif kind == 'line' and not {'control', 'via', 'route', 'bus', 'fromOffset', 'toOffset'} & item.keys():
            shape = _connector(ident, item, identifiers)
        elif kind in ('line', 'polyline'):
            shape = _freeform(ident, item, identifiers)
        elif kind == 'table':
            shape = _table(ident, item)
        elif kind == 'chart':
            rel = f'rId{len(rels)+1}'
            file = f'chart{ident}.xml'
            sheet = f'data{ident}.xlsx'
            part = 'ppt/charts/' + file
            parts[part] = _bar_chart(item)
            parts[f'ppt/embeddings/{sheet}'] = _workbook(item['labels'], item['values'])
            parts[f'ppt/charts/_rels/{file}.rels'] = _relationships([('rId1', 'package', '../embeddings/' + sheet)])
            rels.append((rel, 'chart', '../charts/' + file))
            overrides[part] = _CHART_TYPE
            defaults['xlsx'] = _SPREADSHEET + 'sheet'
            shape = _graphic(ident, item, _C, f'<c:chart xmlns:c="{_C}" r:id="{rel}"/>')
        elif kind == 'image':
            rel = f'rId{len(rels)+1}'
            ext = {'image/png': 'png', 'image/jpeg': 'jpeg'}[item['mime']]
            file = f'image{ident}.{ext}'
            parts['ppt/media/' + file] = item['data']
            rels.append((rel, 'image', '../media/' + file))
            defaults[ext] = item['mime']
            shape = _image(ident, item, rel)
        else:
            raise ValueError(f'Unsupported PPTX item kind: {kind}')
        return shape

    shapes = [write(item) for item in tree(items)]
    parts[_PRES] = (f'<p:presentation {_NS}><p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rId1"/>'
                    '</p:sldMasterIdLst><p:sldIdLst><p:sldId id="256" r:id="rId2"/></p:sldIdLst>'
                    f'<p:sldSz cx="{_emu(w)}" cy="{_emu(h)}"/><p:notesSz cx="6858000" cy="9144000"/></p:presentation>')
    bg = f'<p:bg><p:bgPr>{_fill(scene["background"])}</p:bgPr></p:bg>'
    parts[_SLIDE] = (f'<p:sld {_NS}><p:cSld>{bg}<p:spTree>{_ROOT_GROUP}{"".join(shapes)}</p:spTree>'
                     f'</p:cSld>{_CLR_INHERIT}</p:sld>')
    parts['ppt/slides/_rels/slide1.xml.rels'] = _relationships(rels)
    parts['[Content_Types].xml'] = _content_types(defaults, overrides)
    return _archive(parts)
