"""Resolve glyph coverage with the same font backend that writes the PDF."""

from functools import lru_cache
import os
from pathlib import Path
import sys


@lru_cache(maxsize=1)
def backend():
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

    return PDFSurface, cairo


_CJK = ('PingFang SC', 'Noto Sans CJK SC', 'Microsoft YaHei', 'Hiragino Sans GB', 'WenQuanYi Zen Hei')
_SYMBOLS = ('Arial', 'STIX Two Text', 'STIX Two Math', 'DejaVu Sans', 'Apple Symbols', 'Cambria Math', 'Noto Sans Math')


@lru_cache(maxsize=128)
def _scaled_font(family, italic, bold):
    _, cairo = backend()
    ctx = cairo.Context(cairo.ImageSurface(cairo.FORMAT_A8, 1, 1))
    ctx.select_font_face(family, cairo.FONT_SLANT_ITALIC if italic else cairo.FONT_SLANT_NORMAL,
                         cairo.FONT_WEIGHT_BOLD if bold else cairo.FONT_WEIGHT_NORMAL)
    return ctx.get_scaled_font()


@lru_cache(maxsize=16384)
def resolve(char, family, italic=False, bold=False):
    """Glyph zero represents the missing character, even in a searchable PDF."""
    if char in '\n\t':
        return family
    candidates = _CJK + _SYMBOLS if ord(char) >= 0x2e80 else _SYMBOLS + _CJK
    for face in (family, *candidates):
        glyphs = _scaled_font(face, italic, bold).text_to_glyphs(0, 0, char, False)
        if glyphs and glyphs[0][0]:
            return face
    return None


def font_runs(text, family, italic=False, bold=False):
    """Coalesce adjacent characters to preserve native, searchable text spans."""
    start, current = 0, None
    for i, char in enumerate(text):
        face = resolve(char, family, italic, bold) or family
        if current and face != current:
            yield current, text[start:i]
            start = i
        current = face
    if current:
        yield current, text[start:]
