"""Export the scene's SVG geometry and text to a one-page vector PDF."""

from functools import lru_cache
import os
from pathlib import Path
import sys


@lru_cache(maxsize=1)
def _renderer():
    # A framework Python on Apple Silicon does not search Homebrew's lib directory.
    key = 'DYLD_FALLBACK_LIBRARY_PATH'
    original = os.environ.get(key)
    brew = Path('/opt/homebrew/lib')
    add_brew = sys.platform == 'darwin' and (brew / 'libcairo.dylib').is_file()
    if add_brew:
        os.environ[key] = os.pathsep.join(filter(None, (original, str(brew))))
    try:
        from cairosvg.surface import PDFSurface, cairo
    except (ImportError, OSError) as exc:
        raise RuntimeError('Scene PDF export requires CairoSVG in the plugin Python environment '
                           'and the Cairo system library. Install with python -m pip install CairoSVG '
                           'and, on macOS, brew install cairo.') from exc
    finally:
        if add_brew:
            if original is None:
                del os.environ[key]
            else:
                os.environ[key] = original

    class FigureSurface(PDFSurface):
        def draw(self, node):
            anchor = node.get('text-anchor')
            # CairoSVG anchors each tspan independently. SVG anchors a whole line of relative runs together.
            if node.tag == 'text' and node.get('data-figurepress-runs') == '1' and anchor in ('middle', 'end'):
                self.context.save()
                try:
                    advance = 0
                    for run in node.children:
                        family = run['font-family'].split(',')[0].strip('"\' ')
                        slant = cairo.FONT_SLANT_ITALIC if run.get('font-style') == 'italic' else cairo.FONT_SLANT_NORMAL
                        weight = cairo.FONT_WEIGHT_BOLD if run.get('font-weight') == 'bold' else cairo.FONT_WEIGHT_NORMAL
                        self.context.select_font_face(family, slant, weight)
                        self.context.set_font_size(float(run['font-size']))
                        advance += sum(self.context.text_extents(char)[4] for char in run.text)
                        run['text-anchor'] = 'start'
                finally:
                    self.context.restore()
                node['x'] = str(float(node['x']) - advance * (0.5 if anchor == 'middle' else 1))
                node['text-anchor'] = 'start'
            super().draw(node)

    return FigureSurface.convert


def pdf_from_svg(svg: bytes) -> bytes:
    """Convert FigurePress's self-contained SVG at 96 px/inch (72 PDF points/inch)."""
    return _renderer()(bytestring=svg, dpi=96)
