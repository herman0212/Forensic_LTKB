"""pHash dùng riêng cho kiểm toán dataset. Không nhập từ pipeline đặc trưng."""

import itertools

import numpy as np
from PIL import Image

from core.quality_groups import reviewed_groups

SIZE = 32
LOW = 8
METHOD = 'dct-32-low8-no-dc-hamming63'
TRANSFORMS = {
    2: Image.Transpose.FLIP_LEFT_RIGHT, 3: Image.Transpose.ROTATE_180,
    4: Image.Transpose.FLIP_TOP_BOTTOM, 5: Image.Transpose.TRANSPOSE,
    6: Image.Transpose.ROTATE_270, 7: Image.Transpose.TRANSVERSE,
    8: Image.Transpose.ROTATE_90,
}
BASIS = np.cos(np.pi / SIZE * np.arange(LOW)[:, None] * (np.arange(SIZE) + .5))
BASIS[0] /= np.sqrt(2)
BASIS *= np.sqrt(2 / SIZE)


def image_phash(path, orientation):
    with Image.open(path) as source:
        image = source.transpose(TRANSFORMS[orientation]) if orientation in TRANSFORMS else source
        gray = np.asarray(image.convert('L').resize((SIZE, SIZE), Image.Resampling.LANCZOS), dtype=float)
    coefficients = (BASIS @ gray @ BASIS.T).ravel()[1:]
    bits = coefficients > np.median(coefficients)
    return int.from_bytes(np.packbits(bits).tobytes(), 'big') >> 1


def near_pairs(entries, hashes, max_distance=6):
    """Gộp nhiều cặp dẫn xuất nghi vấn theo cặp họ ảnh nguồn."""
    pending = {}
    available = [row for row in entries if row['image_id'] in hashes]
    for a, b in itertools.combinations(available, 2):
        if a['split'] == b['split']:
            continue
        parent_a, parent_b = a.get('parent_id') or a['image_id'], b.get('parent_id') or b['image_id']
        hamming = (hashes[a['image_id']] ^ hashes[b['image_id']]).bit_count()
        if hamming > max_distance:
            continue
        if parent_a > parent_b:
            a, b, parent_a, parent_b = b, a, parent_b, parent_a
        key = parent_a, parent_b
        old = pending.get(key)
        closest = dict(image_ids=[a['image_id'], b['image_id']], sha256=[a['current_sha256'], b['current_sha256']],
                       parent_ids=list(key), splits=[a['split'], b['split']], distance=hamming,
                       paths=[a['relative_path'], b['relative_path']])
        if old is None:
            pending[key] = dict(closest, observed_pairs=1)
        elif (hamming, closest['image_ids']) < (old['distance'], old['image_ids']):
            pending[key] = dict(closest, observed_pairs=old['observed_pairs'] + 1)
        else:
            old['observed_pairs'] += 1
    return sorted(pending.values(), key=lambda row: (row['distance'], row['parent_ids']))
