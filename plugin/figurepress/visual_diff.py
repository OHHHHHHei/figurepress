"""Create a compact before/after preview for scene or native edits."""
from pathlib import Path

from preview import render_preview


def visual_diff(before, after, output, width=1600, *, slide=1, page=None):
    """Render two files and place them side by side in one PNG."""
    target = Path(output).expanduser().resolve()
    if target.suffix.lower() != '.png':
        raise ValueError('visual diff output must be a .png file')
    target.parent.mkdir(parents=True, exist_ok=True)
    before_path = target.with_name(target.stem + '-before.png')
    after_path = target.with_name(target.stem + '-after.png')
    first = render_preview(before, before_path, width=width, slide=slide, page=page)
    second = render_preview(after, after_path, width=width, slide=slide, page=page)
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        return {'before': first, 'after': second, 'comparison': None,
                'issues': ['Install Pillow to create the side-by-side comparison.']}
    with Image.open(before_path).convert('RGB') as left, Image.open(after_path).convert('RGB') as right:
        header = 30
        canvas = Image.new('RGB', (left.width + right.width, max(left.height, right.height) + header), 'white')
        canvas.paste(left, (0, header))
        canvas.paste(right, (left.width, header))
        draw = ImageDraw.Draw(canvas)
        draw.text((8, 8), 'Before', fill='black')
        draw.text((left.width + 8, 8), 'After', fill='black')
        canvas.save(target)
    return {'before': first, 'after': second, 'comparison': str(target), 'issues': []}
