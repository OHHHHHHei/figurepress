"""Compact visual feedback for the model, separate from files requested by the author."""

from base64 import b64encode

from fields import _size
from paper_review import PAPER_CHECKS
from png_export import png_from_svg
from quality import check_view
from readability import label_expectations, required_phrases
from vector_export import svg_bytes


THUMBNAIL_EDGE = 1120
LAYOUT_CHECKS = {'low_contrast', 'text_overflow', 'overlap', 'edge_crossing', 'edge_overlap', 'outside_canvas'}


def image_block(png):
    return {'type': 'image', 'mimeType': 'image/png', 'data': b64encode(png).decode('ascii')}


def _thumbnail(scene, svg, png):
    # Reuse a requested PNG at native size. For large scenes rasterize directly
    # at preview resolution, even when the user only needs an editable file.
    w, h = scene['width'], scene['height']
    if png is not None and max(w, h) <= THUMBNAIL_EDGE:
        return png
    scale = min(1, THUMBNAIL_EDGE / max(w, h))
    return png_from_svg(svg or svg_bytes(scene), width=max(1, round(w * scale)))


class SceneReview:
    """Review one render in memory. Keep binary content out of the JSON text result."""

    def __init__(self, inline_preview, target_width_mm, required_text=None, expected_labels=None):
        self.phrases = required_phrases(required_text)
        self.labels = label_expectations(expected_labels)
        self.inline_preview = inline_preview
        self.width_mm = _size(target_width_mm, 'target_width_mm') if target_width_mm is not None else None
        self.png = None

    def inspect(self, scene, svg, png):
        checks = LAYOUT_CHECKS if self.width_mm is None else LAYOUT_CHECKS.union(PAPER_CHECKS)
        if self.phrases:
            checks = checks.union({'missing_text'})
        if self.labels:
            checks = checks.union({'label_mismatch'})
        report = check_view(scene, checks, limit=4, target_width_mm=self.width_mm,
                            phrases=self.phrases, labels=self.labels)
        if self.inline_preview:
            try:
                self.png = _thumbnail(scene, svg, png)
                report['preview'] = 'scene'
            except (RuntimeError, ValueError, OSError) as exc:
                # An unavailable optional rasterizer must not invalidate an editable export.
                report['preview_unavailable'] = (
                    f'{exc} If available, use render_preview on the saved draw.io or PPTX file.'
                )
        return report
