"""Expand quantitative series and their keys into grouped, editable vectors."""

from dataclasses import dataclass
from math import ceil

from fields import _bool, _fields, _list, _number, _point, _size, _text
from text_checks import measure_label
from themes import PALETTES


_BASE = {'kind', 'id', 'x', 'y', 'w', 'fontSize', 'fontFamily', 'textColor'}
_KEY = {'name', 'stroke', 'strokeWidth', 'dashed'}
_COLORS = tuple(PALETTES['categorical'].values())


@dataclass
class Series:
    name: str
    style: dict
    values: list
    lower: list
    upper: list
    fill: str


def _numbers(values, field):
    return [_number(v, field) for v in _list(values, field)]


def _key(spec, index, theme):
    name = _text(spec.get('name'), 'series name')
    if not name.strip():
        raise ValueError('series names must not be blank')
    default = theme.chart if index == 0 else _COLORS[index % len(_COLORS)]
    style = dict(stroke=spec.get('stroke', default), strokeWidth=_size(spec.get('strokeWidth', 2.5), 'strokeWidth'),
                 dashed=_bool(spec.get('dashed', index >= len(_COLORS)), 'dashed'))
    return name, style


def _series(raw, theme, sources):
    """All traces use the same sample order and each interval must contain its value."""
    series, labels = [], None
    for i, spec in enumerate(_list(raw.get('series'), 'series')):
        _fields(spec, _KEY | {'dataset', 'values', 'lower', 'upper', 'bandFill'}, 'series')
        name, style = _key(spec, i, theme)
        if ('dataset' in spec) == ('values' in spec):
            raise ValueError(f'{name} needs either dataset or values')
        if 'dataset' in spec:
            key = _text(spec['dataset'], 'dataset')
            if key not in sources:
                raise ValueError(f'unknown dataset {key!r}')
            xs, values = map(list, zip(*sources[key]))
            if labels is not None and labels != xs:
                raise ValueError('linePlot datasets need identical labels in the same order')
            labels = xs
        else:
            values = _numbers(spec['values'], 'values')
        if len(values) < 2 or (series and len(values) != len(series[0].values)):
            raise ValueError('linePlot needs at least two values and equal sample counts')
        lower, upper = [], []
        if {'lower', 'upper', 'bandFill'} & spec.keys():
            lower, upper = (_numbers(spec.get(k), k) for k in ('lower', 'upper'))
            if not (len(lower) == len(values) == len(upper)) or any(
                    not lo <= v <= hi for lo, v, hi in zip(lower, values, upper)):
                raise ValueError(f'{name} needs lower <= value <= upper for each sample')
        series.append(Series(name, style, values, lower, upper, spec.get('bandFill', theme.matrix)))
    return series, labels


def _scales(raw, series, labels):
    count = len(series[0].values)
    if 'xValues' in raw:
        xs = _numbers(raw['xValues'], 'xValues')
        if len(xs) != count or any(a >= b for a, b in zip(xs, xs[1:])):
            raise ValueError('supply one strictly increasing xValues entry per sample')
        labels = [str(x) for x in xs]
    else:
        xs = list(range(1, count+1))
        labels = labels or [str(x) for x in xs]
    low = min(min(s.lower or s.values) for s in series)
    high = max(max(s.upper or s.values) for s in series)
    if 'yDomain' in raw:
        start, end = _point(raw['yDomain'], 'yDomain')
        if start >= end or start > low or end < high:
            raise ValueError('yDomain must increase and include every sample and interval')
        low, high = start, end
    elif low == high:
        pad = abs(low) * 0.1 or 1
        low, high = low-pad, high+pad
    return xs, labels, low, high


def _label(ident, text, style, x, y, align='center'):
    w, h = measure_label(dict(style, text=text))
    w, h = ceil(w+12), ceil(h+4)
    x -= {'left': 0, 'center': w/2, 'right': w}[align]
    return dict(kind='text', id=ident, x=x, y=y-h/2, w=w, h=h, align=align, text=text, **style)


def _legend(items, keys, width, style):
    x, y, row = 0, 0, ceil(style['fontSize']*1.2)+10
    for i, (name, stroke) in enumerate(keys, 1):
        label = _label(f'key-{i}', name, style, 0, 0, 'left')
        entry_width = label['w'] + 32
        if entry_width > width:
            raise ValueError('increase legend width or shorten series names')
        if x and x + entry_width > width:
            x, y = 0, y + row
        items.append(dict(kind='line', id=f'swatch-{i}', x1=x, x2=x+26, y1=y+row/2, y2=y+row/2, **stroke))
        items.append(dict(label, x=x+32, y=y+(row-label['h'])/2))
        x += entry_width + 16
    return y + row


def plot_sources(items, prefix='', positioned=True):
    """Locate movable plot sources. A repeated or auto-placed copy has no independent origin."""
    for item in items:
        name = prefix + item['id']
        if item['kind'] == 'linePlot':
            yield name, item if positioned else None
        elif item['kind'] == 'group':
            yield from plot_sources(item['items'], name+'-', positioned and 'layout' not in item)
        elif item['kind'] == 'repeat':
            for i in range(1, item['count']+1):
                yield from plot_sources(item['items'], f'{name}-{i}-', False)


def derived_fields(part):
    """Coordinates and tick values must continue to follow the common scale."""
    if part.startswith('band-'):
        return {'points', 'closed'}
    if part.startswith(('series-', 'x-tick-', 'y-tick-')) or part in ('x-axis', 'y-axis'):
        return {'x1', 'x2', 'y1', 'y2', 'control', 'via', 'from', 'to', 'route'}
    if part.startswith(('x-', 'y-')) and part[2:].isdigit():
        return {'x', 'y', 'dx', 'dy', 'text', 'runs'}
    return set()


def _plot_edits(name, series, overrides):
    """Keep the trace and its swatch in sync without pinning computed data coordinates."""
    for i, trace in enumerate(series, 1):
        line = overrides.get(f'{name}-series-{i}', {})
        key = overrides.get(f'{name}-swatch-{i}', {})
        if not all(isinstance(p, dict) for p in (line, key)):
            raise ValueError('overrides must contain objects')
        for field in trace.style:
            if field in line and field in key and line[field] != key[field]:
                raise ValueError(f'{name}: conflicting {field} for series {i} and its legend')
            if field in line or field in key:
                trace.style[field] = line.get(field, key.get(field))


def _plot(raw, width, style, theme, sizing):
    _fields(raw, _BASE | {'h', 'series', 'xValues', 'yDomain', 'xLabel', 'yLabel', 'legend'}, 'linePlot')
    height = _size(raw.get('h', 280), 'h')
    series, labels = _series(raw, theme, sizing.sources)
    xs, labels, low, high = _scales(raw, series, labels)
    # Equal samples can legitimately coincide with another trace or an axis.
    bus = sizing.prefix + raw['id']
    if sizing.overrides:
        _plot_edits(bus, series, sizing.overrides)
    items, top = [], 0
    if _bool(raw.get('legend', True), 'legend'):
        top = _legend(items, [(s.name, s.style) for s in series], width, style)
    row = ceil(style['fontSize']*1.2)+8
    if 'yLabel' in raw:
        items.append(_label('y-label', _text(raw['yLabel'], 'yLabel'), style, 0, top+row/2, 'left'))
        top += row
    top += row/2
    bottom = height - row * (2 if 'xLabel' in raw else 1)
    ticks = [low, (low+high)/2, high]
    for precision in range(5, 18):
        y_text = [f'{v:.{precision}g}' for v in ticks]
        if len(set(y_text)) == 3:
            break
    left = max(_label('', v, style, 0, 0)['w'] for v in y_text)+5
    right = width - _label('', labels[-1], style, 0, 0)['w']/2
    left = max(left, _label('', labels[0], style, 0, 0)['w']/2)
    if bottom-top < 2*row or right-left < 3*row:
        raise ValueError('increase linePlot width or height to fit axes and legend')
    x_positions = [left + (x-xs[0])/(xs[-1]-xs[0])*(right-left) for x in xs]

    def y(value):
        return bottom - (value-low)/(high-low)*(bottom-top)

    def points(values):
        return [[px, y(v)] for px, v in zip(x_positions, values)]

    for i, s in enumerate(series, 1):
        if s.lower:
            items.append(dict(kind='polyline', id=f'band-{i}', closed=True, fill=s.fill, stroke='none',
                              points=points(s.upper)+points(s.lower)[::-1]))
    axis = dict(kind='line', stroke=theme.stroke, strokeWidth=1, bus=bus)
    items.append(dict(axis, id='x-axis', x1=left, x2=right, y1=bottom, y2=bottom))
    items.append(dict(axis, id='y-axis', x1=left, x2=left, y1=top, y2=bottom))
    for i, (value, text) in enumerate(zip(ticks, y_text), 1):
        items.append(_label(f'y-{i}', text, style, left-5, y(value), 'right'))
        items.append(dict(axis, id=f'y-tick-{i}', x1=left-5, x2=left, y1=y(value), y2=y(value)))
    if 'xLabel' in raw:
        items.append(_label('x-label', _text(raw['xLabel'], 'xLabel'), style, (left+right)/2, height-row/2))
    # Keep both endpoints and thin only the tick labels, never the observations.
    last_left = right - _label('', labels[-1], style, 0, 0)['w']/2
    previous = 0
    for i, (px, text) in enumerate(zip(x_positions, labels), 1):
        label = _label(f'x-{i}', text, style, px, bottom+row/2+2)
        if 1 < i < len(xs) and (label['x'] < previous or label['x']+label['w'] > last_left):
            continue
        previous = label['x']+label['w']
        items.append(label)
        items.append(dict(axis, id=f'x-tick-{i}', x1=px, x2=px, y1=bottom, y2=bottom+4))
    for i, s in enumerate(series, 1):
        trace = points(s.values)
        line = dict(kind='line', id=f'series-{i}', x1=trace[0][0], y1=trace[0][1],
                    x2=trace[-1][0], y2=trace[-1][1], fill='none', bus=bus, **s.style)
        spec = raw['series'][i-1]
        if 'dataset' in spec:
            line['plotDataset'] = spec['dataset']
        if len(trace) > 2:
            line['via'] = trace[1:-1]
        items.append(line)
    if sizing.overrides:
        for item in items:
            patch = sizing.overrides.get(bus+'-'+item['id'], {})
            if isinstance(patch, dict) and derived_fields(item['id']).intersection(patch):
                raise ValueError(f'{bus}: edit the plot source instead of overriding sample coordinates or ticks')
    return items


def plot_group(raw, theme, sizing):
    width = _size(raw.get('w', 480), 'w')
    settings = {**sizing.defaults, **raw}
    style = {key: settings[key] for key in ('textColor', 'fontFamily', 'bold') if key in settings}
    style['fontSize'] = _size(raw.get('fontSize', sizing.defaults.get('fontSize', 14)), 'fontSize')
    if raw['kind'] == 'legend':
        _fields(raw, _BASE | {'entries'}, 'legend')
        keys, items = [], []
        for i, entry in enumerate(_list(raw.get('entries'), 'entries')):
            _fields(entry, _KEY, 'entry')
            keys.append(_key(entry, i, theme))
        _legend(items, keys, width, style)
    else:
        items = _plot(raw, width, style, theme, sizing)
    return dict(kind='group', id=raw['id'], items=items, native=True)
