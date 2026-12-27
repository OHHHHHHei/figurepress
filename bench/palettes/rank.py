"""Rank unordered color pairs and complete palettes by figure count."""

from collections import Counter, defaultdict
import argparse
import csv
from itertools import combinations
import json
from pathlib import Path
import re

import numpy as np
from sklearn.cluster import KMeans

from extract import oklab


# Confirmed as different crops of the same figure by visual review. A shared
# paper title alone is insufficient: other figures from that paper still count.
OVERLAP = {
    'P056_F1_p04': 'neurips2024-0955',
    'P057_F1_p03': 'neurips2024-2466',
    'P079_F1_p03': 'acl2024-2024.acl-long.778',
    'P132_F1_p04': 'cvpr2025-Liu_Enhancing_Online_Continual_Learning_with_Plug-and-Play_State_Space_Model_and_CVPR_2025_paper',
    'P163_F1_p03': 'icml2025-1367',
}


def records(cache, samples):
    for source in ('gallery', 'mechanisms'):
        index = json.loads((cache / f'{source}.json').read_text(encoding='utf-8'))
        for row in index:
            key = row['id']
            if key not in samples or OVERLAP.get(key) in samples:
                continue
            yield dict(id=key, source=source, title=row['title'], venue=row['venue'].lower(),
                       paper=re.sub(r'\W', '', row['title'].casefold()), year=row['year'],
                       url=row.get('paper') or row['source_url'], pattern=row.get('pattern', 'mechanism'),
                       **samples[key])


def classify(rows, groups):
    """One vote per local mode, regardless of image size or region area."""
    pixels = [color for r in rows for color in r['colors']]
    features = oklab([c['rgb'] for c in pixels])
    # Compress radial chroma so that distinct pastel hues retain their identity.
    chroma = np.hypot(features[:, 1], features[:, 2])
    features[:, 1:] *= (0.52 / np.sqrt(chroma))[:, None]
    model = KMeans(n_clusters=groups, n_init=10, random_state=42).fit(features)
    distances = np.sum((features - model.cluster_centers_[model.labels_]) ** 2, axis=1)
    for color, cluster, distance in zip(pixels, model.labels_, distances):
        color['cluster'] = int(cluster)
        color['distance'] = float(distance)
        color['hex'] = '#%02X%02X%02X' % tuple(color['rgb'])
    for row in rows:
        # Colors arrive in decreasing area order. Keep the largest swatch per family.
        row['swatches'] = {c['cluster']: c for c in reversed(row['colors'])}
    counts = Counter(key for r in rows for key in r['swatches'])
    order = {c: f'C{i:02}' for i, (c, _) in enumerate(counts.most_common(), 1)}
    for row in rows:
        row['swatches'] = {order[k]: c for k, c in row['swatches'].items()}


def groups_for(rows, kind):
    """Index each unordered combination only once per image."""
    hits = defaultdict(list)
    for row in rows:
        keys = tuple(sorted(row['swatches']))
        if kind == 'set':
            if len(keys) >= 2:
                hits[keys].append(row)
        else:
            for key in combinations(keys, 2 if kind == 'pair' else 1):
                hits[key].append(row)
    return hits


def ranking(rows, kind, limit=100):
    hits = groups_for(rows, kind)
    ordered = sorted(hits, key=lambda key: (-len(hits[key]), key))
    for rank, key in enumerate(ordered[:limit], 1):
        matches = hits[key]
        # Show one jointly observed palette. Do not average unrelated examples.
        example = min(matches, key=lambda r: sum(r['swatches'][k]['distance'] for k in key))
        yield dict(id=key[0] if kind == 'color' else f'{kind}-{rank:03}',
                   families=list(key), colors=[example['swatches'][k]['hex'] for k in key],
                   count=len(matches), exclusive=sum(len(r['swatches']) == len(key) for r in matches),
                   papers=len({r['paper'] for r in matches}),
                   main=sum(r['source'] == 'gallery' for r in matches),
                   through_2026=sum(r['year'] <= 2026 for r in matches),
                   example=example['id'])


def summarize(rows):
    histogram = Counter(len(r['swatches']) for r in rows)
    return dict(figures=len(rows), papers=len({r['paper'] for r in rows}),
                main=sum(r['source'] == 'gallery' for r in rows),
                through_2026=sum(r['year'] <= 2026 for r in rows),
                multi=len(rows)-histogram[0]-histogram[1],
                histogram=dict(sorted(histogram.items())))


def write_csv(path, data):
    with path.open('w', encoding='utf-8-sig', newline='') as target:
        writer = csv.DictWriter(target, fieldnames=list(data[0]))
        writer.writeheader()
        writer.writerows(data)


def export(rows, directory, groups):
    directory.mkdir(parents=True, exist_ok=True)
    summary = summarize(rows)
    summary['clusters'] = groups
    papers = {r['id']: r['url'] for r in rows}
    catalog = dict(summary=summary)
    for kind in ('color', 'pair', 'set'):
        entries = list(ranking(rows, kind))
        catalog[kind] = entries
        for item in entries:
            item['paper_url'] = papers[item['example']]
        table = [dict(item, families=' '.join(item['families']), colors=' '.join(item['colors']),
                      share=round(item['count']/len(rows), 6), supplement=item['count']-item['main'])
                 for item in entries]
        write_csv(directory/f'{kind}.csv', table)
    figures = []
    for r in rows:
        swatches = sorted(r['swatches'].items())
        figures.append(dict(id=r['id'], source=r['source'], venue=r['venue'], year=r['year'], pattern=r['pattern'],
                            n_colors=len(swatches), families=' '.join(k for k, _ in swatches),
                            colors=' '.join(c['hex'] for _, c in swatches),
                            flat_share=r['flat'], title=r['title'], paper_url=r['url']))
    write_csv(directory/'figures.csv', figures)
    # One entry per line keeps the generated color catalog readable in diffs.
    parts = ['  "summary": ' + json.dumps(summary)]
    for kind in ('color', 'pair', 'set'):
        lines = ',\n'.join('    ' + json.dumps(entry) for entry in catalog[kind])
        parts.append(f'  "{kind}": [\n{lines}\n  ]')
    (directory/'gallery_palettes.json').write_text('{\n' + ',\n'.join(parts) + '\n}\n', encoding='utf-8')
    print(summary)
    print('Top pairs', [(d['colors'], d['count']) for d in catalog['pair'][:5]])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('samples', type=Path)
    parser.add_argument('--cache', type=Path, default=Path.home()/'.cache/figurepress')
    parser.add_argument('--groups', type=int, default=32)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    samples = json.loads(args.samples.read_text(encoding='utf-8'))
    rows = list(records(args.cache, samples))
    classify(rows, args.groups)
    export(rows, args.out, args.groups)
