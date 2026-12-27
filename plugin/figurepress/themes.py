"""Scene-wide visual defaults. Existing, unthemed sources retain their original appearance."""

from dataclasses import dataclass, replace
from functools import lru_cache
import json
from pathlib import Path
from string import ascii_lowercase
from typing import Optional


# Only explicit references such as "$accent" use a palette. Numeric slots are
# ordered fills, not automatic bins for data. A literal color always stays literal.
PALETTES = {
    'mono': {'accent': '#171717', 'tint': '#EDEDED', 'a': '#222222', 'b': '#666666',
             'aTint': '#D8D8D8', 'bTint': '#F0F0F0',
             '1': '#F3F3F3', '2': '#C7C7C7', '3': '#939393', '4': '#606060', '5': '#292929'},
    'focus': {'accent': '#A0472E', 'tint': '#F9EAE4'},
    'paired': {'a': '#215F8A', 'b': '#A54D18', 'aTint': '#E4EFF7', 'bTint': '#F9ECDD'},
    'categorical': {'a': '#225B89', 'b': '#A14F10', 'c': '#176D5C', 'd': '#754B86'},
    'sequential': {'1': '#EDF4F8', '2': '#BEDAE8', '3': '#80B3CF', '4': '#4082AA', '5': '#144C72'},
    'diverging': {'1': '#215F8A', '2': '#A5CDE3', '3': '#F4F3EF', '4': '#ECC098', '5': '#A54D18'},
}


@lru_cache(maxsize=1)
def _catalog():
    """The published snapshot is local and loaded only on the first gallery request."""
    return json.loads(Path(__file__).with_name('gallery_palettes.json').read_text(encoding='utf-8'))


@lru_cache(maxsize=1)
def _gallery_slots():
    return {entry['id']: dict(zip(ascii_lowercase, entry['colors']))
            for kind in ('pair', 'set') for entry in _catalog()[kind]}


def list_palettes(*, kind='pair', color_count=None, offset=0, limit=3):
    """Return a short, ranked selection of co-occurring pairs or complete color sets."""
    if kind not in ('pair', 'set'):
        raise ValueError('kind must be pair or set')
    if type(limit) is not int or not 1 <= limit <= 10:
        raise ValueError('limit must be between 1 and 10')
    if type(offset) is not int or offset < 0:
        raise ValueError('offset must be a non-negative integer')
    if color_count is not None:
        if type(color_count) is not int or color_count < 2:
            raise ValueError('color_count must be an integer of at least 2')
        if kind == 'pair' and color_count != 2:
            raise ValueError('choose kind set for more than two colors')
    catalog = _catalog()
    matches = [r for r in catalog[kind] if color_count is None or len(r['colors']) == color_count]
    return dict(kind=kind, figures=catalog['summary']['figures'], matched=len(matches),
                results=matches[offset:offset+limit])


def _palette(name):
    if isinstance(name, str):
        if name in PALETTES:
            return PALETTES[name]
        if name in _gallery_slots():
            return _gallery_slots()[name]
    raise ValueError('unknown palette. Use list_palettes for a gallery ID or choose ' + ', '.join(PALETTES))


@dataclass(frozen=True)
class Theme:
    stroke: str
    text: str
    chart: str
    matrix: str
    component_fill: Optional[str]
    network_edge: str
    process_shape: str
    palette: Optional[str] = None

    def resolve_color(self, value):
        if not isinstance(value, str) or not value.startswith('$'):
            return value
        if self.palette is None:
            raise ValueError(f'{value} requires a scene palette')
        colors = _palette(self.palette)
        if value[1:] not in colors:
            raise ValueError(f'{value} is not defined in palette {self.palette}')
        return colors[value[1:]]


CLASSIC = Theme(stroke='#334155', text='#172B3A', chart='#27857E', matrix='#D4E3EB',
                component_fill='#E4F1F7', network_edge='#94A3B8', process_shape='roundRect')
PAPER = Theme(stroke='#394146', text='#202529', chart='#536F7D', matrix='#DCE2E5',
              component_fill=None, network_edge='#92999E', process_shape='rect')


def scene_theme(scene):
    # Existing scenes with an explicit canvas retain their original defaults.
    name = scene.get('theme', 'classic' if 'width' in scene or 'height' in scene else 'paper')
    if name not in ('paper', 'classic'):
        raise ValueError('theme must be paper or classic')
    theme = PAPER if name == 'paper' else CLASSIC
    if 'palette' not in scene:
        return theme
    palette = scene['palette']
    _palette(palette)
    return replace(theme, palette=palette)
