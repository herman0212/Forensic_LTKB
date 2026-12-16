"""Assemble a VISION-only snapshot and seal development and eligible test families."""

from collections import Counter, defaultdict
from datetime import datetime, timezone
from itertools import combinations
from pathlib import Path

from core.dataset_variants import DIFFICULTIES, SCENARIOS, build_variant
from core.exiftool import ExifToolError, executable_path, extract_metadata_batch, field, validate_readable_jpeg
from core.quality_near_duplicate import METHOD, image_phash, near_pairs
from core.sha256 import sha256_file
from core.stage_b_quality import survey_social
from core.tool_artifacts import classify_deltas, control_report
from scripts.collect_vision import LEDGER, PILOT, ROOT, SOCIAL_LEDGER, load
from scripts.experiment_data import FROZEN
from scripts.survey_metadata import write_json
from scripts.v2_dataset import MANIFEST as V2, round_robin

BASE = ROOT / 'outputs/v3'
DATA = ROOT / 'dataset/v3'
MANIFEST = BASE / 'dataset/manifest.json'
TEST = BASE / 'dataset/final_test.json'
RECEIPT = BASE / 'dataset/receipt.json'
TARGET = dict(original=1200, manipulated=600, benign_processed=200)
MIN_TEST_FAMILIES = 20
MIN_TEST_DEVICES = 4
DISTANCE = 10
SEED = 42
SPLITS = ('train', 'validation', 'test')
NATURES = ('explicit_inconsistency', 'plausible_change', 'metadata_removal', 'insufficient_information')
MODEL_BRANDS = {'iPhone 7': 'apple', 'SM-G930F': 'samsung', 'F5121': 'sony',
                'VTR-L29': 'huawei', 'Moto G (5)': 'motorola'}


def time_value(raw, tag):
    try:
        return datetime.strptime(str(field(raw, tag)), '%Y:%m:%d %H:%M:%S')
    except ValueError:
        return None


def verified_nature(row, before, after):
    scenario = row.get('scenario')
    if scenario == 'M05':
        return 'metadata_removal', 'Các lệnh xóa và sự vắng mặt của tag đích đã được xác minh trên bản sao.'
    if scenario in ('M01', 'M06'):
        b = [time_value(before, tag) for tag in ('DateTimeOriginal', 'CreateDate', 'ModifyDate')]
        a = [time_value(after, tag) for tag in ('DateTimeOriginal', 'CreateDate', 'ModifyDate')]
        if all(b + a) and b[0] == b[1] == b[2] and a[1:] == b[1:] and abs((a[0] - b[0]).total_seconds()) >= 86400:
            return 'explicit_inconsistency', 'Hai thời điểm phụ giữ nguyên và đồng ý với nguồn; mốc chụp đổi ít nhất một ngày.'
        if a[0] is None:
            return 'insufficient_information', 'Thiếu thời điểm chụp có thể diễn giải sau thao tác.'
    if scenario == 'M03':
        make, model = field(after, 'Make'), field(after, 'Model')
        claimant = MODEL_BRANDS.get(str(model))
        if claimant and make and make == field(before, 'Make') and claimant != str(make).strip().casefold():
            return 'explicit_inconsistency', 'Mẫu ghi đè thuộc hãng khác trong danh mục tạo đối chứng, hãng gốc vẫn nguyên.'
    if scenario:
        return 'plausible_change', 'Thay đổi đích đã xác minh; không đủ chứng cứ định sẵn để gắn nhãn mâu thuẫn rõ.'
    return 'insufficient_information', 'Không có quy trình can thiệp dương theo thiết kế; giữ lịch sử xử lý riêng.'


def candidate_rows():
    pilot = [dict(row, split='train', url=row['source_url'], sha256=row['current_sha256']) for row in load(PILOT)]
    ledger = [row for row in load(LEDGER, {}).values() if row['status'] == 'downloaded']
    return sorted(pilot + ledger, key=lambda row: (SPLITS.index(row['split']), row['image_id']))


def serial(row):
    return int(row['image_id'].rsplit('_', 1)[-1])


def burst(a, b, dates):
    if a['device_id'] != b['device_id'] or abs(serial(a) - serial(b)) > 2:
        return False
    t1, t2 = dates.get(a['image_id']), dates.get(b['image_id'])
    return t1 is not None and t2 is not None and abs((t1 - t2).total_seconds()) <= 3


def group_families(rows, hashes, dates):
    roots = {row['image_id']: row['image_id'] for row in rows}

    def root(key):
        while roots[key] != key:
            key = roots[key]
        return key

    edges = []
    for a, b in combinations(rows, 2):
        first, second = a['image_id'], b['image_id']
        distance = (hashes[first] ^ hashes[second]).bit_count()
        is_burst = burst(a, b, dates)
        if distance <= DISTANCE or is_burst:
            left, right = sorted((root(first), root(second)))
            roots[right] = left
            edges.append(dict(a=first, b=second, hamming=distance, burst=is_burst))
    return {key: root(key) for key in roots}, edges


def scan(exe, historical):
    rows = candidate_rows()
    old = {row['image_id']: row for row in historical if row['label'] == 'original'}
    historical_test = {row['image_id'] for row in old.values() if row['split'] == 'test'}
    digests = {row['current_sha256'] for row in historical}
    hashes, dates, accepted, metadata, rejected = {}, {}, [], {}, []
    exact = set()
    for offset in range(0, len(rows), 18):
        group = rows[offset:offset+18]
        verified = {}
        for row in group:
            try:
                path = (ROOT / row['relative_path']).resolve()
                if not path.is_relative_to(ROOT / 'dataset') or not row['url'].startswith('https://lesc.dinfo.unifi.it/VISION/dataset/'):
                    raise ValueError('Nguồn ngoài VISION')
                validate_readable_jpeg(path)
                digest = sha256_file(path)
                if digest != row['sha256'] or digest in exact:
                    raise ValueError('Trùng SHA-256 hoặc sai biên nhận')
                exact.add(digest)
                verified[path] = row
            except (ValueError, OSError, SyntaxError) as error:
                rejected.append(dict(image_id=row['image_id'], reason=str(error)))
        records = extract_metadata_batch(list(verified), exe, 120) if verified else {}
        for path, row in verified.items():
            identity = row['image_id']
            raw = records.get(path, {})
            make, model = field(raw, 'Make'), field(raw, 'Model')
            if not make or not model or sha256_file(path) != row['sha256']:
                rejected.append(dict(image_id=identity, reason='Thiếu nhận diện EXIF hoặc SHA-256 đổi'))
                continue
            hashes[identity] = image_phash(path, field(raw, 'Orientation'))
            dates[identity] = time_value(raw, 'DateTimeOriginal')
            metadata[identity] = raw
            accepted.append(dict(image_id=identity, parent_id=None, relative_path=row['relative_path'],
                                 split=row['split'], device_id=row['device_id'], device_make=str(make),
                                 device_model=str(model), model_key=[str(make).strip().casefold(), str(model).strip().casefold()],
                                 label='original', source='VISION', source_url=row['url'], scenario=None, difficulty=None,
                                 nature='insufficient_information', original_sha256=row['sha256'], current_sha256=row['sha256'],
                                 license='https://creativecommons.org/licenses/by-sa/4.0/'))
    groups, edges = group_families(accepted, hashes, dates)
    families = defaultdict(list)
    for row in accepted:
        row['family_id'] = groups[row['image_id']]
        families[row['family_id']].append(row)
    eligible, reserved = [], []
    occupied_models, occupied_devices = {}, {}
    for family in families.values():
        splits = {row['split'] for row in family}
        if len(splits) != 1:
            rejected.append(dict(ids=[row['image_id'] for row in family], reason='pHash/cảnh liên quan chéo tập'))
            continue
        split = family[0]['split']
        if split == 'test':
            historic = any(row['image_id'] in old or row['current_sha256'] in digests for row in family)
            adjacent = any(a['device_id'] == b['device_id'] and abs(serial(a) - serial(b)) <= 2
                           for a in family for b in old.values())
            if historic or adjacent:
                rejected.append(dict(ids=[row['image_id'] for row in family], reason='Họ V1/V2 hoặc số thứ tự gần ảnh lịch sử'))
                continue
            reserved.extend(family)
            continue
        if any(row['image_id'] in historical_test or occupied_models.get(tuple(row['model_key']), split) != split
               or occupied_devices.get(row['device_id'], split) != split for row in family):
            rejected.append(dict(ids=[row['image_id'] for row in family], reason='Test lịch sử hoặc giao thiết bị'))
            continue
        for row in family:
            occupied_models[tuple(row['model_key'])] = occupied_devices[row['device_id']] = split
        eligible.extend(family)
    reserved = [row for row in reserved if tuple(row['model_key']) not in occupied_models and row['device_id'] not in occupied_devices]
    return eligible, reserved, metadata, hashes, rejected, edges, len(rows)


def assemble():
    if MANIFEST.exists():
        receipt = load(RECEIPT)
        if sha256_file(MANIFEST) != receipt['sha256'] or (TEST.exists() and sha256_file(TEST) != receipt['test_sha256']):
            raise ValueError('Manifest V3 thay đổi')
        return load(MANIFEST)
    historical = load(FROZEN) + load(V2)
    exe = executable_path()
    parents, reserved, metadata, hashes, rejected, edges, captured = scan(exe, historical)
    test_families = len({row['family_id'] for row in reserved})
    test_devices = len({row['device_id'] for row in reserved})
    test_ready = test_families >= MIN_TEST_FAMILIES and test_devices >= MIN_TEST_DEVICES
    if test_ready:
        parents += reserved
    use_social, social_audit = survey_social(parents, load(SOCIAL_LEDGER, {}))
    derived, controls, failures, artifacts = [], [], [], {}
    seen = {row['current_sha256'] for row in parents}
    control_path = BASE / 'dataset/rewrite_progress.json'
    previous = load(control_path, {})

    def add(parent, kind, difficulty=None, pair=None):
        identity = parent['image_id']
        try:
            row, _ = build_variant(parent, metadata[identity], exe, kind, difficulty, pair, DATA / 'derived')
            digest = row['current_sha256']
            if digest in seen:
                raise ValueError('SHA-256 dẫn xuất đã có')
            path = (ROOT / row['relative_path']).resolve()
            after = extract_metadata_batch([path], exe)[path]
            hashes[row['image_id']] = image_phash(path, field(after, 'Orientation'))
            action = row['transformation_history'][0]['requested']
            artifacts[row['image_id']] = classify_deltas(metadata[identity], after, action)
            nature, justification = verified_nature(row, metadata[identity], after)
            derived.append(dict(row, family_id=parent['family_id'], nature=nature, nature_basis=justification))
            seen.add(digest)
            return True
        except (ValueError, KeyError, OSError, ExifToolError) as error:
            failures.append(dict(parent_id=identity, action=kind, difficulty=difficulty, reason=str(error)))
            return False

    schedule = [(scenario, level) for scenario in SCENARIOS for level in DIFFICULTIES]
    for split in SPLITS[1:]:
        ordered = round_robin(row for row in parents if row['split'] == split)
        # In the reduced design at most two manipulated derivatives per parent.
        for index, parent in enumerate(ordered):
            for slot in (0, 7):
                scenario, level = schedule[(index + slot) % len(schedule)]
                add(parent, scenario, level)
        for index, parent in enumerate(ordered):
            pair = use_social.get(parent['image_id'])
            if pair:
                add(parent, 'social', pair=pair)
            else:
                add(parent, ('resize', 'editor_export')[index % 2])
            if index % 4 == 0 and field(metadata[parent['image_id']], 'GPSLatitude') is not None:
                add(parent, 'privacy_gps')
        devices = set()
        for parent in ordered:
            if parent['device_id'] in devices:
                continue
            try:
                key = f"{parent['image_id']}__rewrite_control"
                record = control_report(parent, exe, ROOT, previous.get(key), DATA / 'rewrite_control')
                if record['status'] == 'verified_rewrite' and record['sha256'] not in seen:
                    previous[key] = record
                    write_json(control_path, previous)
                    devices.add(parent['device_id'])
                    seen.add(record['sha256'])
                    controls.append(dict(record, current_sha256=record['sha256'], label='rewrite_control',
                                         nature='insufficient_information', family_id=parent['family_id']))
            except (ValueError, OSError, ExifToolError) as error:
                failures.append(dict(parent_id=parent['image_id'], action='rewrite-control', reason=str(error)))
    rows = parents + derived
    by_id = {row['image_id']: row for row in parents}
    cross = near_pairs(rows, hashes, DISTANCE)
    hold = {by_id[max(zip(pair['splits'], pair['parent_ids']), key=lambda x: SPLITS.index(x[0]))[1]]['family_id']
            for pair in cross}
    rows = [row for row in rows if row['family_id'] not in hold]
    controls = [row for row in controls if row['family_id'] not in hold]
    final = [row for row in rows if row['split'] == 'test']
    if final and len({row['family_id'] for row in final}) < MIN_TEST_FAMILIES:
        rows = [row for row in rows if row['split'] != 'test']
        controls = [row for row in controls if row['split'] != 'test']
        final = []
    scopes = defaultdict(set)
    for row in rows + controls:
        scopes[row['family_id']].add(row['split'])
        if row.get('parent_id') and by_id[row['parent_id']]['family_id'] != row['family_id']:
            raise ValueError('Sai biên nhận họ ảnh')
    if any(len(group) != 1 for group in scopes.values()) or near_pairs(rows, hashes, DISTANCE):
        raise ValueError('Phát hiện chéo tập chưa xử lý')
    if len(rows) != len({row['current_sha256'] for row in rows}):
        raise ValueError('Trùng SHA-256')
    write_json(BASE / 'dataset/qc.json', dict(acquired=captured, rejected=rejected, edges=edges, held=sorted(hold),
               method=METHOD, threshold=DISTANCE, cross_split_remaining=0, reserved=reserved,
               reserved_families=test_families, reserved_devices=test_devices, min_test_families=MIN_TEST_FAMILIES,
               min_test_devices=MIN_TEST_DEVICES, social=social_audit, preparation_failures=failures))
    write_json(BASE / 'dataset/tool_artifacts.json', dict(deltas=artifacts, controls=controls))
    write_json(BASE / 'dataset/rewrite_controls.json', controls)
    write_json(MANIFEST.with_name('train.json'), [row for row in rows if row['split'] == 'train'])
    if final:
        write_json(TEST, final)
    write_json(MANIFEST, rows)
    write_json(RECEIPT, dict(sha256=sha256_file(MANIFEST), test_sha256=sha256_file(TEST) if final else None,
                            train_sha256=sha256_file(MANIFEST.with_name('train.json')), seed=SEED,
                            labels={split: dict(Counter(row['label'] for row in rows if row['split'] == split)) for split in SPLITS},
                            families={split: len({row['family_id'] for row in rows if row['split'] == split}) for split in SPLITS},
                            frozen=datetime.now(timezone.utc).isoformat()))
    return rows


if __name__ == '__main__':
    print(len(assemble()))
