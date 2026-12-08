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
        from cairosvg import svg2pdf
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
    return svg2pdf


def pdf_from_svg(svg: bytes) -> bytes:
    """Convert FigurePress's self-contained SVG at 96 px/inch (72 PDF points/inch)."""
    return _renderer()(bytestring=svg, dpi=96)
