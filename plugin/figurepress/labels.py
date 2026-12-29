"""Line breaking and placement of editable annotations after connector routing."""

from math import ceil, dist, hypot
import re

from fields import _bool, _number, _point, _size, _text
from text_checks import measure_label


def wrap_text(style):
    """Break at word or CJK boundaries, preserving explicit newlines and single long tokens."""
    if not _bool(style.get('wrap', False), 'wrap'):
        return style
    if 'runs' in style:
        raise ValueError('wrap is for plain text only')
    width = _size(style.get('w'), 'wrap width') - 12
    lines = []
    for paragraph in _text(style.get('text', ''), 'text').split('\n'):
        line = ''
        for word in re.findall(r'\s+|[\u3000-\u9fff]|[^\s\u3000-\u9fff]+', paragraph):
            if line and not word.isspace() and measure_label(dict(style, text=line+word))[0] > width:
                lines.append(line.rstrip())
                line = ''
            line += word
        lines.append(line.rstrip())
    return dict(style, text='\n'.join(lines))


def _anchor(line, t):
    start, end = (line['x1'], line['y1']), (line['x2'], line['y2'])
    if 'control' in line:
        # The line between the two interpolated points is tangent to the quadratic.
        control = line['control']
        a = [(1-t)*u+t*v for u, v in zip(start, control)]
        b = [(1-t)*u+t*v for u, v in zip(control, end)]
    else:
        points = [start, *line.get('via', []), end]
        segments = list(zip(points, points[1:]))
        remaining = t * sum(dist(a, b) for a, b in segments)
        for a, b in segments:
            length = dist(a, b)
            if length and remaining <= length:
                t = remaining/length
                break
            remaining -= length
    dx, dy = b[0]-a[0], b[1]-a[1]
    return a[0]+t*dx, a[1]+t*dy, dx, dy


def connector_label(line):
    """Place the annotation on the upper or right side without covering the stroke."""
    label = _text(line['label'], 'label')
    t = _number(line.get('labelPosition', 0.5), 'labelPosition')
    if not label.strip() or not 0 <= t <= 1:
        raise ValueError('provide a nonempty label and a labelPosition between 0 and 1')
    style = {key: line[key] for key in ('fontSize', 'fontFamily', 'textColor', 'italic', 'bold')}
    width, height = measure_label(dict(style, text=label))
    w, h = ceil(width+12), ceil(height+4)
    x, y, dx, dy = _anchor(line, t)
    if 'labelOffset' in line:
        ox, oy = _point(line['labelOffset'], 'labelOffset')
    else:
        length = hypot(dx, dy) or 1
        nx, ny = dy/length, -dx/length
        if ny > 0 or (ny == 0 and nx < 0):
            nx, ny = -nx, -ny
        clearance = (abs(nx)*w + abs(ny)*h + line['strokeWidth'])/2 + 3
        ox, oy = nx*clearance, ny*clearance
    return dict(kind='text', id=line['id']+'-label', x=x-w/2+ox, y=y-h/2+oy,
                w=w, h=h, text=label, align='center', **style)
