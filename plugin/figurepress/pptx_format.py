"""Read direct DrawingML styles and change only the requested attributes."""

from copy import deepcopy
from xml.etree import ElementTree as ET

from fields import _fields, _text
from pptx_export import _BASELINES, _emu, _font_size
from scene import _bool, _style, _text_runs
from xml_text import child, tag


TEXT = {'fontFamily', 'fontSize', 'bold', 'italic', 'textColor', 'align'}
PAINT = {'fill', 'stroke', 'strokeWidth', 'dashed', 'arrow'}
_FILLS = {'noFill', 'solidFill', 'gradFill', 'blipFill', 'pattFill', 'grpFill'}
_ALIGN = {'left': 'l', 'center': 'ctr', 'right': 'r'}


def ensure(parent, name, before=()):
    """Insert new OOXML properties in schema order without reordering existing children."""
    el = child(parent, name)
    if el is None:
        el = ET.Element('a:' + name)
        pos = next((i for i, n in enumerate(parent) if tag(n) in before), len(parent))
        parent.insert(pos, el)
    return el


def _replace(parent, names, name, before):
    for el in list(parent):
        if tag(el) in names:
            parent.remove(el)
    return ensure(parent, name, before)


def _color(node):
    if child(node, 'noFill') is not None:
        return 'none'
    for name, prefix in [('srgbClr', '#'), ('schemeClr', 'theme:')]:
        color = child(node, 'solidFill', name)
        if color is not None:
            return prefix + color.get('val', '')
    return None


def _paint(parent, value):
    # Shape fill, line fill, text fill and cell fill have different trailing elements.
    after = {'ln', 'effectLst', 'effectDag', 'scene3d', 'sp3d', 'extLst', 'prstDash', 'custDash',
             'round', 'bevel', 'miter', 'headEnd', 'tailEnd', 'highlight', 'uLnTx', 'uLn',
             'uFillTx', 'uFill', 'latin', 'ea', 'cs', 'sym', 'hlinkClick', 'hlinkMouseOver', 'rtl', 'headers'}
    fill = _replace(parent, _FILLS, 'noFill' if value == 'none' else 'solidFill', after)
    if value != 'none':
        ET.SubElement(fill, 'a:srgbClr', val=value[1:])


def paint_style(props):
    line = child(props, 'ln')
    style = {}
    for key, parent in (('fill', props), ('stroke', line)):
        color = _color(parent)
        if color is not None:
            style[key] = color
    if line is not None:
        if 'w' in line.attrib:
            style['strokeWidth'] = int(line.get('w')) / 9525
        dash = child(line, 'prstDash')
        if dash is not None:
            style['dashed'] = dash.get('val') != 'solid'
        end = child(line, 'tailEnd')
        if end is not None:
            style['arrow'] = end.get('type', 'none') != 'none'
    return style


def set_paint(props, style):
    if 'fill' in style:
        _paint(props, style['fill'])
    if not style.keys() & (PAINT - {'fill'}):
        return
    line = ensure(props, 'ln', {'effectLst', 'effectDag', 'scene3d', 'sp3d', 'extLst'})
    if 'stroke' in style:
        _paint(line, style['stroke'])
    if 'strokeWidth' in style:
        line.set('w', str(_emu(style['strokeWidth'])))
        if not style['strokeWidth']:
            _paint(line, 'none')
    if 'dashed' in style:
        dash = _replace(line, {'prstDash', 'custDash'}, 'prstDash',
                        {'round', 'bevel', 'miter', 'headEnd', 'tailEnd', 'extLst'})
        dash.set('val', 'dash' if style['dashed'] else 'solid')
    if 'arrow' in style:
        ensure(line, 'tailEnd', {'extLst'}).set('type', 'triangle' if style['arrow'] else 'none')


def checked_style(raw, allowed):
    _fields(raw, allowed, 'style')
    normalized = _style(raw, 'rect')
    return {key: normalized[key] if key in normalized else _bool(value, key) for key, value in raw.items()}


def _font_style(props):
    result = {}
    if props is None:
        return result
    font = child(props, 'latin')
    if font is None:
        font = child(props, 'ea')
    if font is not None:
        result['fontFamily'] = font.get('typeface', '')
    if 'sz' in props.attrib:
        result['fontSize'] = int(props.get('sz')) / 75
    for name, key in [('b', 'bold'), ('i', 'italic')]:
        if name in props.attrib:
            result[key] = props.get(name) in ('1', 'true')
    color = _color(props)
    if color:
        result['textColor'] = color
    return result


def read_text(body):
    """Read ordinary runs and fields without interpreting the slide's theme or master."""
    if body is None:
        return {'label': ''}, {}
    paragraphs, runs, style = [], [], {}
    for para in body:
        if tag(para) != 'p':
            continue
        props = child(para, 'pPr')
        defaults = _font_style(child(props, 'defRPr'))
        if props is not None and 'algn' in props.attrib:
            align = props.get('algn')
            style.setdefault('align', next((k for k, v in _ALIGN.items() if v == align), align))
        text = []
        for run in para:
            if tag(run) == 'br':
                text.append('\n')
                continue
            t = child(run, 't')
            if tag(run) not in ('r', 'fld') or t is None or not t.text:
                continue
            text.append(t.text)
            font = child(run, 'rPr')
            fmt = {**defaults, **_font_style(font)}
            if not runs:
                style.update(fmt)
            part = {'text': t.text, 'italic': fmt.get('italic', False)}
            baseline = float(font.get('baseline', '0').rstrip('%')) if font is not None else 0
            if baseline:
                part['script'] = 'super' if baseline > 0 else 'sub'
            runs.append(part)
        paragraphs.append(''.join(text))
    result = {'label': '\n'.join(paragraphs)}
    if '\n' not in result['label'] and (len(runs) > 1 or any('script' in r for r in runs)):
        result['runs'] = runs
    return result, style


def _set_font(props, style):
    if 'fontFamily' in style:
        before = {'sym', 'hlinkClick', 'hlinkMouseOver', 'rtl', 'extLst'}
        for name in ('cs', 'ea', 'latin'):
            ensure(props, name, before).set('typeface', style['fontFamily'])
            before.add(name)
    if 'fontSize' in style:
        props.set('sz', str(_font_size(style['fontSize'])))
    if 'textColor' in style:
        _paint(props, style['textColor'])
    for name, key in [('b', 'bold'), ('i', 'italic')]:
        if key in style:
            props.set(name, str(int(style[key])))


def _replace_text(body, change, style):
    if 'runs' in change and 'label' in change:
        raise ValueError('choose label or runs')
    rich = 'runs' in change
    if rich:
        lines = [_text_runs(change['runs'], style.get('italic', False))]
    else:
        lines = [[{'text': line}] for line in _text(change['label'], 'label').split('\n')]
    old = [el for el in body if tag(el) == 'p']
    for para in old:
        if any(tag(n) in ('fld', 'AlternateContent', 'm', 'oMath', 'oMathPara') for n in para):
            raise ValueError('cannot replace a field or native Office equation with a text label')
        body.remove(para)
    for i, line in enumerate(lines):
        template = old[min(i, len(old)-1)] if old else ()
        para = ET.SubElement(body, 'a:p')
        for el in template:
            if tag(el) == 'pPr':
                para.append(deepcopy(el))
        fonts = [child(r, 'rPr') for r in template if tag(r) == 'r']
        for j, part in enumerate(line):
            run = ET.SubElement(para, 'a:r')
            font = fonts[min(j, len(fonts)-1)] if fonts else None
            if font is not None:
                font = deepcopy(font)
                run.append(font)
                font.attrib.pop('baseline', None)
            if rich:
                font = ensure(run, 'rPr')
                font.set('i', str(int(part['italic'])))
                if 'script' in part:
                    font.set('baseline', str(_BASELINES[part['script']]))
            ET.SubElement(run, 'a:t').text = part['text']
        for el in template:
            if tag(el) == 'endParaRPr':
                para.append(deepcopy(el))


def set_text(body, change, style):
    if 'label' in change or 'runs' in change:
        _replace_text(body, change, style)
        if 'runs' in change and 'italic' in style:
            # Per-run italic overrides have already been applied.
            style = {k: v for k, v in style.items() if k != 'italic'}
    if not style.keys() & TEXT:
        return
    for para in body:
        if tag(para) != 'p':
            continue
        props = ensure(para, 'pPr', {'r', 'br', 'fld', 'endParaRPr'})
        if 'align' in style:
            props.set('algn', _ALIGN[style['align']])
        if not style.keys() & (TEXT - {'align'}):
            continue
        _set_font(ensure(props, 'defRPr', {'extLst'}), style)
        for run in para:
            if tag(run) in ('r', 'fld', 'br'):
                _set_font(ensure(run, 'rPr', {'t', 'pPr'}), style)
            elif tag(run) == 'endParaRPr':
                _set_font(run, style)
