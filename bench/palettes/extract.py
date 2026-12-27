"""Estimate substantial flat design colors. All color distances are in OKLab."""

from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import argparse
import json

import numpy as np
from PIL import Image


def oklab(rgb):
    """Convert an array of 8-bit sRGB triples to perceptual coordinates."""
    rgb = np.asarray(rgb, dtype=np.float64) / 255
    linear = np.where(rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4)
    lms = linear @ np.array([[0.41222147, 0.21190350, 0.08830246],
                             [0.53633254, 0.68069955, 0.28171884],
                             [0.05144599, 0.10739696, 0.62997870]])
    return np.cbrt(lms) @ np.array([[0.21045426, 1.97799850, 0.02590404],
                                    [0.79361779, -2.42859221, 0.78277177],
                                    [-0.00407205, 0.45059371, -0.80867577]])


def flat_samples(image):
    """Sample the interiors of shapes, skipping text edges and highly textured regions."""
    image.thumbnail((900, 900), Image.Resampling.LANCZOS)
    if image.mode != 'RGB':
        rgba = image.convert('RGBA')
        image = Image.new('RGB', rgba.size, 'white')
        image.paste(rgba, mask=rgba.getchannel('A'))
    # Nine samples across a 5 x 5 area, at every other pixel.
    rgb = np.asarray(image)[::2, ::2]
    center = rgb[1:-1, 1:-1]
    lo, hi = center.copy(), center.copy()
    for y in range(3):
        for x in range(3):
            neighbor = rgb[y:y + len(center), x:x + center.shape[1]]
            np.minimum(lo, neighbor, out=lo)
            np.maximum(hi, neighbor, out=hi)
    flat = (hi - lo).max(axis=2) <= 12
    return center[flat], flat.size


def modes(pixels):
    """Find common colors cheaply, retaining the observed RGB values inside each bin."""
    # Group neighboring JPEG values before converting the small histogram to OKLab.
    r, g, b = (pixels.astype(np.int32) >> 3).T
    bins = (r << 10) + (g << 5) + b
    sizes = np.bincount(bins, minlength=32768)
    used = np.flatnonzero(sizes)
    means = np.column_stack([np.bincount(bins, channel, minlength=len(sizes))[used]
                             for channel in pixels.T]) / sizes[used, None]
    lab = oklab(means)
    chroma = np.hypot(lab[:, 1], lab[:, 2])
    colored = (chroma >= 0.016) & (lab[:, 0] >= 0.20)
    return bins, used[colored], sizes[used][colored], lab[colored]


def modal_rgb(pixels):
    """Return a real, common pixel in the peak bin, rather than a synthetic centroid."""
    r, g, b = pixels.astype(np.int32).T
    rgb, counts = np.unique((r << 16) + (g << 8) + b, return_counts=True)
    return list(int(rgb[counts.argmax()]).to_bytes(3, 'big'))


def extract(path):
    with Image.open(path) as image:
        pixels, area = flat_samples(image)
    bins, ids, sizes, lab = modes(pixels)
    # Yellow, peach and green fills often have nearly identical lightness.
    lab[:, 1:] *= 1.5
    # A color has to cover real area and a share of the colored interior.
    minimum = max(0.0015 * area, 0.02 * sizes.sum())
    colors = []
    # Merge only around the current mode, never along a chain of intermediate tones.
    for i in np.argsort(-sizes, kind='stable'):
        if sizes[i] == 0:
            continue  # Already assigned to a larger mode.
        if sizes[i] < 0.00045 * area:
            break
        distance = np.sum((lab - lab[i]) ** 2, axis=1)
        near = distance < 0.035 ** 2
        count = sizes[near].sum()
        # Diffuse gradients do not form a concentrated mode.
        if count >= minimum and sizes[distance < 0.012 ** 2].sum() >= count * 0.40:
            rgb = modal_rgb(pixels[bins == ids[i]])
            colors.append(dict(rgb=rgb, coverage=round(float(count / area), 5)))
        sizes[near] = 0
    return dict(flat=round(len(pixels) / area, 4), colors=sorted(colors, key=lambda c: -c['coverage']))


def paths(root, cache):
    for source, key in [('gallery', 'image'), ('mechanisms', 'preview')]:
        rows = json.loads((cache / f'{source}.json').read_text(encoding='utf-8'))
        for row in rows:
            yield row['id'], root / source / row[key]


def run(root, cache, target, workers):
    files = dict(paths(root, cache))
    present = {key: path for key, path in files.items() if path.is_file()}
    if len(present) != len(files):
        raise ValueError(f'Found {len(present)} of {len(files)} indexed images. Check the two source directories.')
    print(f'Processing {len(present)} images', flush=True)
    with ProcessPoolExecutor(max_workers=workers) as pool:
        results = dict(zip(present, pool.map(extract, present.values(), chunksize=12)))
    target.write_text(json.dumps(results, separators=(',', ':')), encoding='utf-8')
    print('Colors per image before global clustering', sorted(Counter(len(r['colors']) for r in results.values()).items()))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path, help='contains gallery/ and mechanisms/ in upstream layout')
    parser.add_argument('--cache', default=Path.home()/'.cache/figurepress', type=Path)
    parser.add_argument('--workers', type=int, default=4)
    parser.add_argument('--out', type=Path, default=Path('extracted.json'))
    args = parser.parse_args()
    run(args.root, args.cache, args.out, args.workers)
