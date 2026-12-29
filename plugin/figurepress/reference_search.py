"""Look up public figure metadata by layout. Search is independent of rendering."""

import json
import math
from pathlib import Path
from functools import lru_cache
from io import BytesIO
from urllib.parse import quote

from fields import _size, _text


SOURCES = {
    'gallery': ('qwdwqfwq/topconf-paper-figure-gallery', 'data/figures.json'),
    'mechanisms': ('wengyuechuan/cs-mechanism-diagrams', 'metadata/figures.json'),
}
PATTERNS = ('conceptual', 'architecture', 'teaser', 'pipeline', 'framework', 'taxonomy')
STUDIES = ('selection', 'paths', 'comparison')
STUDY_FILE = Path(__file__).parent / 'skills/draw-research-figure/references/studies.json'
CACHE = Path.home() / '.cache' / 'figurepress'


def _index(source, refresh):
    """Fetch only the public manifest. Search terms and manuscript data stay local."""
    path = CACHE / (source + '.json')
    if path.is_file() and not refresh:
        return json.loads(path.read_text(encoding='utf-8'))
    from urllib.request import urlopen
    repo, filename = SOURCES[source]
    url = f'https://raw.githubusercontent.com/{repo}/main/{filename}'
    with urlopen(url, timeout=20) as response:
        data = response.read()
    rows = json.loads(data)
    if not isinstance(rows, list) or not rows:
        raise ValueError(f'No figure records in {url}')
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return rows


def _ratio(row):
    if 'crop_bbox' in row:
        left, top, right, bottom = row['crop_bbox']
        return (right - left) / (bottom - top)
    return row['w'] / row['h']


def _reference(row, source):
    repo, _ = SOURCES[source]
    image, paper = (row['image'], row['paper']) if source == 'gallery' else (row['preview'], row['source_url'])
    result = dict(id=row['id'], title=row['title'], paper=paper,
                  preview=f'https://github.com/{repo}/blob/main/{quote(image)}',
                  aspect_ratio=round(_ratio(row), 3))
    pdf = row.get('pdf_source' if source == 'gallery' else 'pdf_url')
    if pdf:
        result['pdf'] = pdf
    for key in ('venue', 'year', 'question', 'observe', 'avoid'):
        if key in row:
            result[key] = row[key]
    if source == 'gallery':
        result.update(pattern=row['pattern'])
        if 'figure_number' in row:
            result['figure'] = row['figure_number']
    else:
        result.update(layout=row['layout_style'], visual=row['visual_style'], figure=row['figure_number'])
        if row.get('caption'):
            result['caption'] = row['caption'][:280]
    if row.get('pdf_page') is not None:
        result['page'] = row['pdf_page']
    return result


def search_references(*, source='gallery', query='', pattern=None, layout=None, visual=None,
                      aspect_ratio=None, limit=3, refresh=False, study=None):
    """Return a few candidates, ordered by relative distance to the target width/height."""
    if not isinstance(source, str) or source not in SOURCES:
        raise ValueError('source must be gallery or mechanisms')
    if type(limit) is not int or not 1 <= limit <= 10:
        raise ValueError('limit must be between 1 and 10')
    if not isinstance(refresh, bool):
        raise ValueError('refresh must be a boolean')
    if source == 'gallery' and (layout or visual):
        raise ValueError('layout and visual require source mechanisms')
    if pattern and (source != 'gallery' or pattern not in PATTERNS):
        raise ValueError('pattern requires source gallery and a known figure type')
    if aspect_ratio is not None:
        _size(aspect_ratio, 'aspect_ratio')
    terms = _text(query, 'query').casefold().split()
    if study is None:
        rows = _index(source, refresh)
    else:
        if study not in STUDIES or source != 'gallery' or refresh:
            raise ValueError('study requires a known built-in gallery pair without refresh')
        rows = json.loads(STUDY_FILE.read_text(encoding='utf-8'))[study]
    matches = []
    for row in rows:
        if pattern and row['pattern'] != pattern:
            continue
        if layout and row['layout_style'] != layout:
            continue
        if visual and row['visual_style'] != visual:
            continue
        if terms:
            description = (row['title'] + ' ' + row.get('caption', '')).casefold()
            if not all(term in description for term in terms):
                continue
        matches.append(row)
    if aspect_ratio is not None:
        matches.sort(key=lambda r: abs(math.log(_ratio(r) / aspect_ratio)))
    return dict(source=source, indexed=len(rows), matched=len(matches),
                results=[_reference(row, source) for row in matches[:limit]])


@lru_cache(maxsize=12)
def _thumbnail(url):
    from urllib.request import urlopen
    from PIL import Image

    with urlopen(url, timeout=6) as response:
        data = response.read(12 * 1024 * 1024)
    with Image.open(BytesIO(data)) as image:
        image.thumbnail((720, 420))
        buffer = BytesIO()
        image.save(buffer, 'PNG')
        return buffer.getvalue()


def reference_previews(result):
    """Attach at most three images in result order. Keep metadata usable offline."""
    repo, _ = SOURCES[result['source']]
    prefix = f'https://github.com/{repo}/blob/main/'
    for row in result['results'][:3]:
        path = row['preview'].removeprefix(prefix)
        try:
            png = _thumbnail(f'https://raw.githubusercontent.com/{repo}/main/{path}')
        except (ImportError, OSError, ValueError) as exc:
            row['preview_unavailable'] = str(exc)
            continue
        yield row, png
