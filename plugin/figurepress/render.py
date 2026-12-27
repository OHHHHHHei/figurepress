"""Batch rendering entry points used by the CLI and the persistent MCP server."""

from collections import Counter
from pathlib import Path

from pptx_export import pptx_bytes
from scene import BOXES, line_points, normalize
from vector_export import drawio_bytes, svg_bytes
from scene_schema import load_scene, migrate_scene


_VECTOR_WRITERS = {'drawio': drawio_bytes, 'pptx': pptx_bytes, 'svg': svg_bytes}
DEFAULT_FORMATS = tuple(_VECTOR_WRITERS)
FORMATS = (*DEFAULT_FORMATS, 'png', 'pdf')


def _line_extrema(item):
    points = line_points(item)
    if 'control' not in item:
        return points
    start, control, end = points
    extrema = [start, end]
    # A control point can be outside the canvas while the curve stays inside.
    for a, b, c in zip(start, control, end):
        denominator = a - 2*b + c
        if denominator:
            t = (a-b) / denominator
            if 0 < t < 1:
                extrema.append(tuple((1-t)**2*p + 2*t*(1-t)*q + t*t*r
                                     for p, q, r in zip(start, control, end)))
    return extrema


def _outside_canvas(scene):
    outside = []
    for item in scene['items']:
        if item['kind'] in BOXES:
            x, y = item['x'], item['y']
            points = [(x, y), (x + item['w'], y + item['h'])]
        elif item['kind'] == 'line':
            points = _line_extrema(item)
        else:
            points = item['points']
        if any(x < 0 or y < 0 or x > scene['width'] or y > scene['height'] for x, y in points):
            outside.append(item['id'])
    return outside


def render_figure(scene, output, formats=None, base_dir=None, *, review=None):
    """Render all requested files from the same validated scene, in paint order."""
    formats = DEFAULT_FORMATS if formats is None else formats
    if not isinstance(formats, (list, tuple)) or not formats or not all(f in FORMATS for f in formats):
        raise ValueError('formats must be a nonempty list of ' + ', '.join(FORMATS))
    if not isinstance(output, (str, Path)) or not str(output).strip():
        raise ValueError('output must be a file stem')
    stem = Path(output).expanduser().resolve()
    scene = normalize(scene, base_dir)
    destinations = {fmt: stem.parent / (stem.name + '.' + fmt) for fmt in formats}
    sources = {item['src'] for item in scene['items'] if 'src' in item}
    if sources:
        for dest in destinations.values():
            if dest.resolve() in sources or (dest.exists() and any(dest.samefile(src) for src in sources)):
                raise ValueError(f'{dest} would replace a source image; choose a different output stem')
    outside = _outside_canvas(scene)
    # Finish format-specific validation and serialization before writing the first file.
    documents = {fmt: _VECTOR_WRITERS[fmt](scene) for fmt in dict.fromkeys(formats) if fmt in _VECTOR_WRITERS}
    svg = documents.get('svg')
    if svg is None and ('png' in formats or 'pdf' in formats):
        svg = svg_bytes(scene)
    if 'png' in formats:
        from png_export import png_from_svg
        documents['png'] = png_from_svg(svg)
    if 'pdf' in formats:
        from pdf_export import pdf_from_svg
        documents['pdf'] = pdf_from_svg(svg)
    stem.parent.mkdir(parents=True, exist_ok=True)
    files = {}
    for fmt, data in documents.items():
        dest = destinations[fmt]
        dest.write_bytes(data)
        files[fmt] = str(dest)
    result = {'files': files, 'objects': len(scene['items']), 'kinds': dict(Counter(i['kind'] for i in scene['items'])),
              'outside_canvas': outside}
    if 'pdf' in formats:
        from text_checks import missing_glyphs
        missing = [dict(id=i, family=f, characters=c) for i, f, c in missing_glyphs(scene['items'])]
        if missing:
            result['missing_glyphs'] = missing
    if 'png' in formats:
        result['png_renderer'] = 'resvg (scene preview)'
    if review is not None:
        result['review'] = review(scene, svg, documents.get('png'))
    return result


def render_file(source, output, formats=None, *, svg=False, review=None):
    source = Path(source).expanduser().resolve()
    if svg:
        from svg_import import scene_from_svg
        if (formats is None or 'svg' in formats) and Path(str(output) + '.svg').expanduser().resolve() == source:
            raise ValueError('the output SVG would replace the reference; choose a different output stem')
        scene = scene_from_svg(source)
    else:
        scene, source = load_scene(source)
    return render_figure(migrate_scene(scene), output, formats, source.parent, review=review)
