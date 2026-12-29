"""Compile a normalized FigurePress scene into an editable diagram or an SVG."""

from base64 import b64encode
from html import escape
import json
from urllib.parse import quote
from zlib import compressobj


import vector_path
from fields import SCRIPT_SCALE
from groups import tree
from scene import SIDES, line_points, port_factors


def _num(value):
    return format(value, ".12g")


def _attr(text):
    # XML normalizes literal newlines and tabs inside attributes to spaces.
    return escape(text, quote=True).replace("\n", "&#10;").replace("\t", "&#9;").replace("\r", "&#13;")


def _id(item):
    return "n-" + item["id"]


def _box(item):
    return item["x"], item["y"], item["w"], item["h"]


def _bounds(points):
    xs, ys = zip(*points)
    x, y = min(xs), min(ys)
    return x, y, max(xs) - x or 1, max(ys) - y or 1


def chart_type_metrics(item):
    """The same fitted label size is used for rendering and print review."""
    title_lines = 1 + item["text"].count("\n") if item["text"] else 0
    label_lines = 1 + max(text.count("\n") for text in item["labels"])
    font = min(item["fontSize"], item["h"] / (3 + title_lines + label_lines) / 1.2)
    return font, title_lines, label_lines


def chart_parts(item):
    """Local coordinates shared by the SVG preview and draw.io's editable group."""
    w, h, values, labels = item["w"], item["h"], item["values"], item["labels"]
    title = item["text"]
    font, title_lines, label_lines = chart_type_metrics(item)
    line_height = font * 1.2
    title_h, labels_h = line_height * title_lines, line_height * label_lines
    pad = min(w * 0.05, h * 0.04, 8)
    left, right = pad, w - pad
    top, base = pad + title_h + line_height, h - pad - labels_h
    plot_h = max(0, base - top)
    step = (right - left) / len(values)
    ceiling = max(values) or 1
    label_style = {**item, "kind": "text", "fill": "none", "stroke": "none", "align": "center", "fontSize": font}
    if title:
        yield "title", {**label_style, "x": 0, "y": pad, "w": w, "h": title_h, "text": title}
    for idx, (label, value) in enumerate(zip(labels, values)):
        slot = left + idx * step
        bar_h = (value / ceiling) * plot_h
        yield f"bar-{idx}", {**item, "kind": "rect", "x": slot + 0.2 * step, "y": base - bar_h,
                              "w": 0.6 * step, "h": bar_h, "text": "", "stroke": "none"}
        number = str(value)
        if number.endswith(".0"):
            number = number[:-2]
        yield f"value-{idx}", {**label_style, "x": slot, "y": base - bar_h - line_height,
                                "w": step, "h": line_height, "text": number}
        yield f"label-{idx}", {**label_style, "x": slot, "y": base, "w": step, "h": labels_h, "text": label}
    yield "axes", {**item, "kind": "polyline", "points": [(left, top), (left, base), (right, base)],
                   "closed": False, "arrow": False, "fill": "none", "text": ""}


def _parts(item):
    if item["kind"] == "chart":
        yield from chart_parts(item)
        return
    rows = item["rows"]
    cw, ch = item["w"] / len(rows[0]), item["h"] / len(rows)
    for r, row in enumerate(rows):
        for c, text in enumerate(row):
            yield f"r{r}c{c}", {**item, "kind": "rect", "x": c * cw, "y": r * ch, "w": cw, "h": ch, "text": text}


def _mx_vertex(cell_id, parent, style, box, text=""):
    x, y, w, h = map(_num, box)
    return (f'<mxCell id="{_attr(cell_id)}" parent="{_attr(parent)}" value="{_attr(text)}" '
            f'style="{_attr(style)}" vertex="1"><mxGeometry x="{x}" y="{y}" width="{w}" height="{h}" '
            'as="geometry"/></mxCell>')


def _mx_paint(item):
    dash = 'dashed=1;dashPattern=3 3;' if item.get('dashed') else ''
    rotation = f'rotation={_num(item["rotation"])};' if item.get('rotation') and not item.get('part') else ''
    return f'fillColor={item["fill"]};strokeColor={item["stroke"]};strokeWidth={_num(item["strokeWidth"])};{dash}{rotation}'


def _mx_rotation(item):
    return f'rotation={_num(item["rotation"])};' if item.get('rotation') else ''


def _mx_type(item):
    rich = 'runs' in item
    font_style = int(item['bold']) + (2 if item.get('italic') and not rich else 0)
    return (f'html={int(rich)};whiteSpace=nowrap;verticalAlign=middle;spacing=0;spacingLeft=4;spacingRight=4;'
            f'align={item["align"]};fontFamily={item["fontFamily"]};fontSize={_num(item["fontSize"])};'
            f'fontStyle={font_style};fontColor={item["textColor"]};')


def _mx_label(item):
    if 'runs' not in item:
        return item['text']
    spans = []
    for run in item['runs']:
        content = escape(run['text'], quote=False)
        if run['italic']:
            content = f'<i>{content}</i>'
        if 'script' in run:
            tag = 'sup' if run['script'] == 'super' else 'sub'
            content = f'<{tag}>{content}</{tag}>'
        spans.append(content)
    return '<span style="white-space:pre">' + ''.join(spans) + '</span>'


def _mx_point(point, role=""):
    attr = f' as="{role}"' if role else ""
    return f'<mxPoint x="{_num(point[0])}" y="{_num(point[1])}"{attr}/>'


def _mx_edge(item, cell_id, parent):
    points = line_points(item) if item["kind"] == "line" else item["points"]
    style = (f'edgeStyle=none;noEdgeStyle=1;rounded=0;html=0;startArrow=none;'
             f'endArrow={"block" if item["arrow"] else "none"};endFill=1;endSize=6;{_mx_paint(item)}{_mx_meta(item)}')
    if 'control' in item:
        style += 'curved=1;'
    if item.get('route'):
        style += 'fpRoute=orthogonal;'
    terminals = ""
    geometry = ""
    for field, terminal, port, point in (("from", "source", "exit", points[0]), ("to", "target", "entry", points[-1])):
        if item.get(field):
            terminals += f' {terminal}="{_attr("n-" + item[field])}"'
            side = item[field+'Side']
            x, y = item.get(field+'Port', SIDES[side])
            style += f'{port}X={x};{port}Y={y};{port}Perimeter=0;'
            if field+'Offset' in item:
                style += f'fp{field}Side={side};fp{field}Offset={item[field+"Offset"]};'
        else:
            geometry += _mx_point(point, terminal + "Point")
    if len(points) > 2:
        geometry += '<Array as="points">' + "".join(_mx_point(p) for p in points[1:-1]) + '</Array>'
    return (f'<mxCell id="{_attr(cell_id)}" parent="{_attr(parent)}" edge="1" style="{_attr(style)}"{terminals}>'
            f'<mxGeometry relative="1" as="geometry">{geometry}</mxGeometry></mxCell>')


def _mx_stencil(item, cell_id, parent):
    custom = item['kind'] == 'path'
    points = vector_path.vertices(item['d']) if custom else item["points"]
    x, y, w, h = _bounds(points)
    path = []
    if custom:
        operations = vector_path.commands(item['d'])
    else:
        operations = [('M' if i == 0 else 'L', [p]) for i, p in enumerate(points)] + [('Z', [])]
    for op, pairs in operations:
        attrs = []
        for i, (px, py) in enumerate(pairs, 1):
            suffix = str(i) if len(pairs) > 1 else ''
            attrs.append(f'x{suffix}="{_num((px-x)/w*100)}" y{suffix}="{_num((py-y)/h*100)}"')
        path.append(f'<{vector_path.STENCIL[op]} {" ".join(attrs)}/>')
    # Editable custom draw.io shapes store their small stencil as deflated URI-encoded XML.
    name = 'Path' if custom else 'Polygon'
    xml = f'<shape name="{name}" w="100" h="100" aspect="variable" strokewidth="inherit"><foreground><path>'
    xml += "".join(path) + '</path><fillstroke/></foreground></shape>'
    compressor = compressobj(wbits=-15)
    stencil = b64encode(compressor.compress(quote(xml, safe="").encode()) + compressor.flush()).decode("ascii")
    return _mx_vertex(cell_id, parent, f'shape=stencil({stencil});{_mx_paint(item)}{_mx_meta(item)}', (x, y, w, h))


def _mx_meta(item):
    style = ''
    if not item.get('part') and item['kind'] not in ('table', 'chart'):
        style = 'fpId=' + quote(item['id'], safe='') + ';'
    if item['kind'] == 'polyline':
        style += 'fpKind=polyline;'
    if item.get('plotDataset'):
        style += 'fpPlotDataset=' + quote(item['plotDataset'], safe='') + ';'
    if item.get('bus'):
        style += 'fpBus=' + quote(item['bus'], safe='') + ';'
    if item.get('stack'):
        style += 'fpStack=' + quote(item['stack'], safe='') + ';'
    if item.get('role') and not item.get('part'):
        style += f'fpRole={item["role"]};'
    if item.get('binding'):
        style += 'fpLink=' + quote(json.dumps(item['binding'], separators=(',', ':')), safe='') + ';'
    return style


def _mx_item(item, cell_id, parent):
    kind = item["kind"]
    if kind == 'path' or (kind == "polyline" and item["closed"]):
        return _mx_stencil(item, cell_id, parent)
    if kind in ("line", "polyline"):
        return _mx_edge(item, cell_id, parent)
    if kind == "image":
        # mxGraph supplies the ';base64' part itself. A literal semicolon would split the style.
        uri = f'data:{item["mime"]},{b64encode(item["data"]).decode("ascii")}'
        style = (f'shape=image;imageAspect=0;imageBackground={item["fill"]};imageBorder={item["stroke"]};'
                 f'strokeWidth={_num(item["strokeWidth"])};image={uri};{_mx_rotation(item)}')
    else:
        shapes = {"rect": "shape=rectangle;", "text": "text;", "roundRect": "shape=rectangle;rounded=1;arcSize=15;",
                  "ellipse": "shape=ellipse;", "diamond": "shape=rhombus;"}
        if 'radius' in item:
            arc = _num(2 * item['radius'])
            shapes['roundRect'] = f'shape=rectangle;rounded=1;absoluteArcSize=1;arcSize={arc};'
        style = shapes[kind] + _mx_paint(item) + _mx_type(item)
    return _mx_vertex(cell_id, parent, style + _mx_meta(item), _box(item), _mx_label(item))


def drawio_bytes(scene: dict) -> bytes:
    """Emit one uncompressed mxGraphModel page, preserving source order as stacking order."""
    width, height = _num(scene["width"]), _num(scene["height"])
    chunks = [f'<mxfile host="FigurePress"><diagram id="page" name="Figure"><mxGraphModel page="1" pageScale="1" '
              f'pageWidth="{width}" pageHeight="{height}" background="{_attr(scene["background"])}" grid="0">'
              '<root><mxCell id="0"/><mxCell id="1" parent="0"/>']
    objects = {obj['id']: obj for obj in scene['items']}

    def write(item, parent):
        cell_id = _id(item)
        if item['kind'] == 'group':
            chunks.append(_mx_vertex(cell_id, parent, "group;" + _mx_rotation(item) + _mx_meta(item), _box(item)))
            for member in item['children']:
                write(member, cell_id)
        elif item['kind'] in ('chart', 'table'):
            style = f'group;fpKind={item["kind"]};fpId={quote(item["id"], safe="")};' + _mx_paint(item) + _mx_meta(item)
            chunks.append(_mx_vertex(cell_id, parent, style, _box(item)))
            for part, member in _parts(item):
                member['part'] = part
                link = member.pop('binding', None)
                if link:
                    member['binding'] = {**link, 'part': part}
                chunks.append(_mx_item(member, f'p-{part}-{item["id"]}', cell_id))
        else:
            if item['kind'] == 'line':
                item = item.copy()
                for end in ('from', 'to'):
                    if end+'Offset' in item:
                        item[end+'Port'] = port_factors(objects[item[end]], item[end+'Side'], item[end+'Offset'])
            chunks.append(_mx_item(item, cell_id, parent))

    for item in tree(scene['items']):
        write(item, "1")
    chunks.append('</root></mxGraphModel></diagram></mxfile>')
    return "".join(chunks).encode("utf-8")


def _svg_text(item):
    if not item["text"]:
        return ""
    x, y, w, h = _box(item)
    anchor, xpos = {"left": ("start", x + 4), "center": ("middle", x + w / 2), "right": ("end", x + w - 4)}[item["align"]]
    lines = item["text"].split("\n")
    size = item["fontSize"]
    first_y = y + h / 2 + size * 0.34 - (len(lines) - 1) * size * 0.6
    italic = ' font-style="italic"' if item.get('italic') else ''
    origin = f' x="{_num(xpos)}" y="{_num(first_y)}" data-figurepress-runs="1"' if 'runs' in item else ''
    # resvg needs a named alternative when the requested font (often Arial) is absent on Linux.
    family = f'{_attr(item["fontFamily"])}, Liberation Sans, DejaVu Sans, sans-serif'
    text = [f'<text text-anchor="{anchor}" font-family="{family}" font-size="{_num(size)}" '
            f'font-weight="{"bold" if item["bold"] else "normal"}"{italic}{origin} fill="{item["textColor"]}" xml:space="preserve">']
    if 'runs' in item:
        previous_shift = 0
        for run in item['runs']:
            script = run.get('script')
            shift = {'sub': 0.21, 'super': -0.43, None: 0}[script] * size
            # Relative dy keeps the whole formula in one SVG text chunk for start/middle/end alignment.
            offset = f' dy="{_num(shift - previous_shift)}"' if shift != previous_shift else ''
            scale = f' font-size="{_num(size * SCRIPT_SCALE)}"' if script else ''
            slant = 'italic' if run['italic'] else 'normal'
            text.append(f'<tspan{offset}{scale} font-style="{slant}">{escape(run["text"], quote=False)}</tspan>')
            previous_shift = shift
    else:
        for i, line in enumerate(lines):
            text.append(f'<tspan x="{_num(xpos)}" y="{_num(first_y + i * size * 1.2)}">{escape(line, quote=False)}</tspan>')
    return "".join(text) + '</text>'


def _svg_item(item):
    kind, color = item["kind"], item["stroke"]
    stroke = f'stroke="{color}" stroke-width="{_num(item["strokeWidth"])}"'
    if item.get('dashed'):
        dash = _num(3 * item['strokeWidth'])
        stroke += f' stroke-dasharray="{dash} {dash}"'
    fill = item["fill"]
    if kind == 'path':
        return f'<path d="{item["d"]}" {stroke} fill="{fill}"/>'
    if kind in ("line", "polyline"):
        marker = f' marker-end="url(#a-{color[1:]})"' if item["arrow"] and color != "none" else ""
        if 'control' in item:
            start, control, end = (f'{_num(x)} {_num(y)}' for x, y in line_points(item))
            return f'<path d="M {start} Q {control} {end}" {stroke} fill="none"{marker}/>'
        if kind == "line" and 'via' not in item:
            x1, y1, x2, y2 = (_num(item[key]) for key in ("x1", "y1", "x2", "y2"))
            return f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" {stroke}{marker}/>'
        tag = "polygon" if item.get("closed") else "polyline"
        vertices = line_points(item) if kind == "line" else item["points"]
        points = " ".join(f'{_num(x)},{_num(y)}' for x, y in vertices)
        return f'<{tag} points="{points}" {stroke} fill="{fill if item.get("closed") else "none"}"{marker}/>'
    x, y, w, h = _box(item)
    if kind in ("table", "chart"):
        children = "".join(_svg_item(child) for _, child in _parts(item))
        return f'<g transform="translate({_num(x)} {_num(y)})">{children}</g>'
    box = f'x="{_num(x)}" y="{_num(y)}" width="{_num(w)}" height="{_num(h)}"'
    if kind == "image":
        uri = f'data:{item["mime"]};base64,{b64encode(item["data"]).decode("ascii")}'
        background = f'<rect {box} fill="{fill}"/>' if fill != "none" else ""
        border = f'<rect {box} fill="none" {stroke}/>' if color != "none" else ""
        return f'{background}<image {box} preserveAspectRatio="none" xlink:href="{uri}"/>{border}'
    paint = f'fill="{fill}" {stroke}'
    if kind == "ellipse":
        shape = f'<ellipse cx="{_num(x + w / 2)}" cy="{_num(y + h / 2)}" rx="{_num(w / 2)}" ry="{_num(h / 2)}" {paint}/>'
    elif kind == "diamond":
        points = ((x + w / 2, y), (x + w, y + h / 2), (x + w / 2, y + h), (x, y + h / 2))
        vertices = " ".join(f'{_num(px)},{_num(py)}' for px, py in points)
        shape = f'<polygon points="{vertices}" {paint}/>'
    elif kind == "text" and fill == color == "none":
        shape = ""
    else:
        radius = f' rx="{_num(item.get("radius", min(w, h)*0.15))}"' if kind == "roundRect" else ""
        shape = f'<rect {box}{radius} {paint}/>'
    return shape + _svg_text(item)


def svg_bytes(scene: dict) -> bytes:
    """Emit a standalone, resolution-independent preview in scene coordinates."""
    w, h = _num(scene["width"]), _num(scene["height"])
    chunks = [f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
              f'width="{w}" height="{h}" viewBox="0 0 {w} {h}"><defs>']
    for color in dict.fromkeys(i["stroke"] for i in scene["items"] if i.get("arrow") and i["stroke"] != "none"):
        chunks.append(f'<marker id="a-{color[1:]}" viewBox="0 0 8 8" refX="8" refY="4" orient="auto" '
                      f'markerWidth="5" markerHeight="5"><path d="M0 0L8 4L0 8Z" fill="{color}"/></marker>')
    chunks.append(f'</defs><rect data-figurepress-background="1" width="{w}" height="{h}" fill="{_attr(scene["background"])}"/>')
    flattened = {item['id'] for item in scene['items'] if item['kind'] in ('chart', 'table')}
    for item in scene["items"]:
        # Keep only the semantics that plain SVG cannot express. Geometry stays editable in the SVG.
        meta = f'data-figurepress-kind="{item["kind"]}"'
        if item.get('rotation'):
            x, y, width, height = _box(item)
            pivot = f'{_num(x + width/2)} {_num(y + height/2)}'
            meta += f' transform="rotate({_num(item["rotation"])} {pivot})"'
        if item.get('bus'):
            meta += f' data-bus="{_attr(item["bus"])}"'
        if item.get('stack'):
            meta += f' data-stack="{_attr(item["stack"])}"'
        if item.get('role'):
            meta += f' data-figurepress-role="{_attr(item["role"])}"'
        if item['kind'] == 'text':
            meta += f' data-size="{_num(item["w"])} {_num(item["h"])}"'
        for end in ('from', 'to'):
            if end in item and item[end] not in flattened:
                if end+'Offset' in item:
                    meta += f' data-{end}-offset="{item[end+"Offset"]}"'
                meta += f' data-{end}="{_attr(item[end])}" data-{end}-side="{item[end + "Side"]}"'
        chunks.append(f'<g id="{_attr(_id(item))}" {meta}>{_svg_item(item)}</g>')
    chunks.append('</svg>')
    return "".join(chunks).encode("utf-8")
