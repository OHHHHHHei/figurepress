"""Export the scene's SVG geometry and text to a one-page vector PDF."""

from functools import lru_cache
from copy import copy

from pdf_fonts import backend, font_runs


def _layout_line(ctx, runs, anchor, x, y, cairo):
    """Position all spans together so switching fonts preserves the line anchor."""
    pieces = []
    advance = 0
    for run in runs:
        family = run['font-family'].split(',')[0].strip('"\' ')
        italic = run.get('font-style') == 'italic'
        bold = run.get('font-weight') == 'bold'
        y += float(run.get('dy', 0))
        for face, text in font_runs(run.text or '', family, italic, bold):
            part = copy(run)
            part.text = text
            part.pop('dy', None)
            part.update({'font-family': face, 'text-anchor': 'start', 'y': str(y)})
            pieces.append((advance, part))
            ctx.select_font_face(face, cairo.FONT_SLANT_ITALIC if italic else cairo.FONT_SLANT_NORMAL,
                                 cairo.FONT_WEIGHT_BOLD if bold else cairo.FONT_WEIGHT_NORMAL)
            ctx.set_font_size(float(run['font-size']))
            advance += sum(ctx.text_extents(char)[4] for char in text)
    left = x - advance * {'middle': 0.5, 'end': 1}.get(anchor, 0)
    for offset, part in pieces:
        part['x'] = str(left + offset)
        yield part


@lru_cache(maxsize=1)
def _renderer():
    PDFSurface, cairo = backend()

    class FigureSurface(PDFSurface):
        def draw(self, node):
            if node.tag == 'text' and node.children:
                anchor = node.get('text-anchor')
                rich = node.get('data-figurepress-runs') == '1'
                lines = [node.children] if rich else [[child] for child in node.children]
                spans = []
                self.context.save()
                try:
                    for line in lines:
                        origin = node if rich else line[0]
                        x, y = float(origin['x']), float(origin['y'])
                        spans.extend(_layout_line(self.context, line, anchor, x, y, cairo))
                finally:
                    self.context.restore()
                node.children = spans
            super().draw(node)

    return FigureSurface.convert


def pdf_from_svg(svg: bytes) -> bytes:
    """Convert FigurePress's self-contained SVG at 96 px/inch (72 PDF points/inch)."""
    return _renderer()(bytestring=svg, dpi=96)
