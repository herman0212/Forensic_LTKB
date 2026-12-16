"""Build a write-isolated VISION snapshot for V2."""

import random
from collections import Counter, defaultdict

from core.dataset_variants import DIFFICULTIES, SCENARIOS, build_variant, check_file
from core.exiftool import ExifToolError, executable_path, field, validate_readable_jpeg
from core.quality_near_duplicate import METHOD, image_phash, near_pairs
from core.sha256 import sha256_file
from core.stage_b_quality import social_origin
from core.tool_artifacts import classify_deltas, control_report
from scripts.collect_vision import LEDGER, PILOT, ROOT, SOCIAL_LEDGER, load
from scripts.experiment_data import FROZEN
from scripts.survey_metadata import write_json

BASE = ROOT / 'outputs/v2'
DATA = ROOT / 'dataset/v2'
MANIFEST = BASE / 'manifest.json'
TARGET = dict(original=1200, manipulated=600, benign_processed=200)
SPLITS = ('train', 'validation', 'test')
DISTANCE = 10


def v1_receipt():
    paths = [ROOT / 'outputs/FINAL_REPORT.md', *sorted(FROZEN.parents[1].rglob('*')),
             *sorted((ROOT / 'models').glob('*'))]
    return {path.relative_to(ROOT).as_posix(): sha256_file(path) for path in paths if path.is_file()}


def round_robin(rows):
    buckets = defaultdict(list)
    for row in sorted(rows, key=lambda row: row['image_id']):
        buckets[row['device_id']].append(row)
    rng = random.Random(20261214)
    for group in buckets.values():
        rng.shuffle(group)
    return [group[i] for i in range(max(map(len, buckets.values()), default=0))
            for _, group in sorted(buckets.items()) if i < len(group)]


def sources():
    v1 = [row for row in load(FROZEN) if row['label'] == 'original']
    previous = {row['image_id'] for row in v1}
    digests = {row['current_sha256'] for row in v1}
    prior_hashes = {}
    for row in v1:
        path = ROOT / row['relative_path']
        if sha256_file(path) != row['current_sha256']:
            raise ValueError(f"V1 gốc thay đổi: {row['image_id']}")
        with_orientation = row.get('orientation')
        if with_orientation is None:
            from PIL import Image
            with Image.open(path) as photo:
                with_orientation = photo.getexif().get(274)
        prior_hashes[row['image_id']] = image_phash(path, with_orientation)

    ledger = load(LEDGER, {})
    available = [dict(row, split='train', url=row['source_url'],
                      sha256=row.get('current_sha256') or row.get('sha256') or row['original_sha256'])
                 for row in load(PILOT)]
    available.extend(row for row in ledger.values() if row['status'] == 'downloaded')
    exe = executable_path()
    rejected, accepted, details, hashes = [], [], {}, {}
    seen = {}
    for candidate in sorted(available, key=lambda row: SPLITS.index(row['split'])):
        identity = candidate['image_id']
        split = candidate['split']
        digest = candidate['sha256']
        if split == 'test' and (identity in previous or digest in digests):
            rejected.append(dict(image_id=identity, reason='V1_parent_or_sha'))
            continue
        try:
            path = (ROOT / candidate['relative_path']).resolve()
            if not path.is_relative_to(ROOT / 'dataset') or not candidate['url'].startswith(
                    'https://lesc.dinfo.unifi.it/VISION/dataset/'):
                raise ValueError('Nguồn ngoài VISION')
            validate_readable_jpeg(path)
            raw, _ = check_file(path, exe, digest)
            phash = image_phash(path, field(raw, 'Orientation'))
            comparisons = {row['image_id']: hashes[row['image_id']] for row in accepted if row['split'] != split}
            if split == 'test':
                comparisons.update(prior_hashes)
            matches = sorted((int((phash ^ other).bit_count()), key) for key, other in comparisons.items()
                             if (phash ^ other).bit_count() <= DISTANCE)
            if digest in seen or matches:
                rejected.append(dict(image_id=identity, reason='sha_or_cross_split_phash_review',
                                     exact=seen.get(digest), matches=matches))
                continue
            make, model = field(raw, 'Make'), field(raw, 'Model')
            if not make or not model:
                raise ValueError('Thiếu hãng hoặc mẫu nhận diện thiết bị')
            model_key = (str(make).casefold().strip(), str(model).casefold().strip())
            if any(tuple(row['model_key']) == model_key and row['split'] != split for row in accepted):
                rejected.append(dict(image_id=identity, reason='make_model_cross_split', model_key=model_key))
                continue
            parent = dict(image_id=identity, parent_id=None, relative_path=candidate['relative_path'],
                          split=split, device_id=candidate['device_id'], device_make=make, device_model=model,
                          model_key=model_key, source='VISION', source_url=candidate['url'], label='original',
                          license=candidate.get('license') or 'https://creativecommons.org/licenses/by-sa/4.0/',
                          original_sha256=digest, current_sha256=digest, scenario=None, difficulty=None)
            accepted.append(parent)
            seen[digest] = identity
            details[identity] = raw
            hashes[identity] = phash
        except (ValueError, OSError, ExifToolError, SyntaxError) as error:
            rejected.append(dict(image_id=identity, reason=str(error)))
    return accepted, details, hashes, rejected, len(available)


def verify_independence(rows, v1_rows):
    test = [row for row in rows if row['split'] == 'test']
    device_splits = defaultdict(set)
    for row in rows:
        device_splits[row['device_id']].add(row['split'])
    return dict(
        exact_overlap_with_v1=sorted({row['current_sha256'] for row in test} &
                                     {row['current_sha256'] for row in v1_rows}),
        parent_overlap_with_v1=sorted({row.get('parent_id') or row['image_id'] for row in test} &
                                      {row.get('parent_id') or row['image_id'] for row in v1_rows}),
        all_jpeg_have_vision_provenance=all(row['source'] == 'VISION' and row['source_url'].startswith(
            'https://lesc.dinfo.unifi.it/VISION/dataset/') for row in rows),
        split_sha_unique=len({row['current_sha256'] for row in rows}) == len(rows),
        devices_crossing_splits=sorted(device for device, partitions in device_splits.items() if len(partitions) > 1),
        v2_test_original_parents=sum(row['label'] == 'original' for row in test),
        v2_test_v1_historical=sorted({row['device_id'] for row in test} &
                                     {row['device_id'] for row in v1_rows if row['split'] == 'test'}),
    )


def publish_independence(rows):
    checks = verify_independence(rows, load(FROZEN))
    if (checks['exact_overlap_with_v1'] or checks['parent_overlap_with_v1'] or checks['devices_crossing_splits']
            or not checks['all_jpeg_have_vision_provenance'] or not checks['split_sha_unique']):
        raise ValueError(f'Không đạt kiểm toán độc lập: {checks}')
    write_json(BASE / 'independence.json', checks)


def assemble():
    if MANIFEST.exists():
        receipt = load(BASE / 'dataset_receipt.json')
        if sha256_file(MANIFEST) != receipt['sha256']:
            raise ValueError('Snapshot V2 đã thay đổi')
        rows = load(MANIFEST)
        publish_independence(rows)
        return rows
    BASE.mkdir(parents=True, exist_ok=True)
    preserved = load(BASE / 'v1_before.json') or v1_receipt()
    write_json(BASE / 'v1_before.json', preserved)
    parents, raw, hashes, rejected, available = sources()
    exe = executable_path()
    seen = {row['current_sha256'] for row in parents}
    parent_map = {row['image_id']: row for row in parents}
    social = defaultdict(list)
    for record in load(SOCIAL_LEDGER, {}).values():
        parent = parent_map.get(record.get('parent_id'))
        if not parent or parent['split'] == 'train' or record.get('status') != 'downloaded':
            continue
        try:
            evidence = social_origin(parent, record, ROOT)
        except (ValueError, OSError) as error:
            rejected.append(dict(image_id=record['image_id'], reason=str(error)))
            continue
        if evidence.get('verified'):
            social[parent['image_id']].append(dict(record, origin_verification=evidence))
    derived, controls, failures, artifacts = [], [], [], {}
    previous_controls = load(BASE / 'rewrite_controls_progress.json', {})
    jobs = [(scenario, difficulty) for difficulty in DIFFICULTIES for scenario in SCENARIOS]

    def add(parent, kind, difficulty=None, pair=None):
        identity = parent['image_id']
        try:
            row, _ = build_variant(parent, raw[identity], exe, kind, difficulty, pair, DATA / 'derived')
            digest = row['current_sha256']
            if digest in seen:
                raise ValueError('SHA-256 dẫn xuất đã có trong snapshot')
            path = ROOT / row['relative_path']
            after, _ = check_file(path, exe, digest)
            phash = image_phash(path, field(after, 'Orientation'))
            action = row['transformation_history'][0]['requested']
            artifacts[row['image_id']] = classify_deltas(raw[identity], after, action)
            derived.append(row)
            seen.add(digest)
            hashes[row['image_id']] = phash
            return True
        except (ValueError, OSError, ExifToolError) as error:
            failures.append(dict(parent_id=identity, scenario=kind, difficulty=difficulty, error=str(error)))
            return False

    for split in SPLITS[1:]:
        group = round_robin(row for row in parents if row['split'] == split)
        if len(group) < 8:
            raise ValueError(f'{split} chỉ có {len(group)} ảnh gốc khả dụng, cần ít nhất 8')
        # A round visits every parent before creating additional siblings.
        total = 0
        for repeat in range(6):
            for index, parent in enumerate(group):
                if total >= 300:
                    break
                scenario, difficulty = jobs[(index + repeat * 5) % len(jobs)]
                total += add(parent, scenario, difficulty)
            if total >= 300:
                break
        benign = 0
        for parent in group:
            pairs = sorted(social[parent['image_id']], key=lambda pair: pair['variant'])
            if pairs and benign < 100:
                benign += add(parent, 'social', pair=pairs[0])
        for kind in ('resize', 'editor_export', 'privacy_gps'):
            for parent in group:
                if benign >= 100:
                    break
                benign += add(parent, kind)
        devices = set()
        for parent in group:
            if len(devices) >= 16:
                break
            if parent['device_id'] in devices:
                continue
            try:
                key = f"{parent['image_id']}__rewrite_control"
                result = control_report(parent, exe, ROOT, previous_controls.get(key), DATA / 'rewrite_control')
                if result['status'] == 'verified_rewrite' and result['sha256'] not in seen:
                    previous_controls[key] = result
                    write_json(BASE / 'rewrite_controls_progress.json', previous_controls)
                    seen.add(result['sha256'])
                    devices.add(parent['device_id'])
                    controls.append(dict(result, current_sha256=result['sha256'], label='rewrite_control'))
            except (ValueError, OSError, ExifToolError) as error:
                failures.append(dict(parent_id=parent['image_id'], scenario='rewrite-control', error=str(error)))
    rows = parents + derived
    cross = near_pairs(rows, hashes, DISTANCE)
    # Hold entire implicated later-side families outside this snapshot pending human review.
    held = set()
    for pair in cross:
        held.add(max(zip(pair['splits'], pair['parent_ids']), key=lambda pair: SPLITS.index(pair[0]))[1])
    rows = [row for row in rows if (row.get('parent_id') or row['image_id']) not in held]
    controls = [row for row in controls if row['parent_id'] not in held]
    main = {row['image_id']: row for row in rows}
    if len(main) != len(rows) or len({row['current_sha256'] for row in rows}) != len(rows):
        raise ValueError('Trùng ID hoặc SHA-256')
    for row in rows + controls:
        if row['label'] == 'original':
            continue
        parent = main[row['parent_id']]
        if parent['split'] != row['split'] or parent['current_sha256'] != (
                row.get('source_sha256') or row['original_sha256']):
            raise ValueError('Sai nhóm nguồn hoặc biên nhận SHA-256 nguồn')
    for split in SPLITS[1:]:
        split_rows = [row for row in rows if row['split'] == split]
        if {row['label'] for row in split_rows} != set(TARGET) or sum(row['label'] == 'original' for row in split_rows) < 8:
            raise ValueError(f'Tập {split} thiếu nhóm hoặc thiếu ảnh nguồn sau QC')
    publish_independence(rows)
    write_json(BASE / 'rewrite_controls.json', controls)
    write_json(BASE / 'tool_artifacts.json', dict(entries=artifacts, controls=controls))
    write_json(BASE / 'leakage.json', dict(method=METHOD, threshold=DISTANCE, excluded_candidates=rejected,
               held_families=sorted(held), flagged_pairs=cross, cross_split_remaining=near_pairs(rows, hashes, DISTANCE),
               test_vs_v1_sha_parent_overlap=0, found_downloaded_with_pilot=available, failures=failures))
    write_json(MANIFEST, rows)
    write_json(BASE / 'dataset_receipt.json', dict(sha256=sha256_file(MANIFEST),
               image_counts={split: dict(Counter(row['label'] for row in rows if row['split'] == split)) for split in SPLITS},
               targets=TARGET, controls=len(controls)))
    return rows


if __name__ == '__main__':
    print(len(assemble()))
