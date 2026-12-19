"""Rasterize a FigurePress scene SVG with the optional in-process resvg wheel."""

from functools import lru_cache
from typing import Optional


@lru_cache(maxsize=1)
def _renderer():
    try:
        from resvg import render, usvg
    except ImportError as exc:
        raise RuntimeError('Scene PNG export requires Python 3.10+ and resvg==0.2.0 in the plugin interpreter. '
                           'Install it with python -m pip install resvg==0.2.0.') from exc
    # The font database is reusable across figures, including system fonts used for CJK fallback.
    options = usvg.Options.default()
    options.load_system_fonts()
    return render, usvg.Tree, options


def png_from_svg(svg: bytes, width: Optional[int] = None, *, crop=None) -> bytes:
    """Return a scene PNG at its intrinsic width or the specified width in pixels."""
    if width is not None and (type(width) is not int or width < 1):
        raise ValueError('PNG width must be a positive integer in pixels')
    render, tree_type, options = _renderer()
    tree = tree_type.from_str(svg.decode('utf-8'), options)
    intrinsic_width, intrinsic_height = tree.int_size()
    if width is None:
        width = intrinsic_width
    scale = width / intrinsic_width
    height = max(1, round(intrinsic_height * scale))
    # The binding expects the six coefficients in row-major affine order.
    left = top = 0
    if crop:
        left, top, right, bottom = crop
        width, height = right-left, bottom-top
    transform = (scale, 0, -left, 0, scale, -top)
    return bytes(render(tree, transform, bg_size=(width, height)))
