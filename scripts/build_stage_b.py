"""Tạo manifest và các biến thể từ những JPEG thật đã thu, không huấn luyện mô hình."""

import argparse
import json
import random
from collections import Counter
from pathlib import Path

from core.dataset_partition import audit, self_plan
from core.dataset_variants import SCENARIOS, DIFFICULTIES, build_variant
from core.integrity import sha256_file
from core.stage_b_quality import safe_file, scene_proxies, survey_social
from core.exiftool_reader import ExifToolError, executable_path, version
from core.metadata_survey import field
from scripts.collect_vision import LICENSE, LEDGER, OUT, PILOT, PLAN, ROOT, SEED, SOCIAL_LEDGER, load
from scripts.survey_metadata import analyze_batch, write_json

MANIFEST = ROOT / 'dataset/manifests/dataset_manifest.json'
STAGE = ROOT / 'outputs/stage2'
SELF = ROOT / 'dataset/source/self_captured'


def inspect(rows, executable):
    results, metadata = {}, {}
    for first in range(0, len(rows), 20):
        batch = rows[first:first + 20]
        paths = [ROOT / row['relative_path'] for row in batch]
        expected = {path: row.get('sha256') or row.get('current_sha256')
                    for path, row in zip(paths, batch)}
        scanned = analyze_batch(paths, executable, 60, expected)
        for path, row in zip(paths, batch):
            item = scanned[path]
            record = item.pop('metadata', None)
            image_id = row['image_id']
            results[image_id] = dict(image_id=image_id, relative_path=row['relative_path'], **item)
            if record is not None:
                metadata[image_id] = record
    return results, metadata


def sources(plan, pilot, ledger, self_rows):
    originals = [dict(row, split='train', pilot=True, license=LICENSE) for row in pilot]
    for row in plan['rows']:
        saved = ledger.get(row['image_id'], {})
        if saved.get('status') == 'downloaded':
            originals.append(dict(row, source='VISION', source_url=row['url'],
                                  license=LICENSE, sha256=saved['sha256'], pilot=False))
    originals.extend(self_rows)
    return originals


def as_original(row, record, digest):
    return dict(image_id=row['image_id'], parent_id=None, relative_path=row['relative_path'],
                source=row['source'], source_url=row.get('source_url'), license=row.get('license'),
                device_id=row['device_id'], device_make=field(record, 'Make'), device_model=field(record, 'Model'),
                label='original', scenario=None, difficulty=None, modified_tags=[], original_sha256=digest,
                current_sha256=digest, split=row['split'], transformation_history=[], pilot=bool(row.get('pilot')))


def ordered_parents(rows, salt):
    rows = sorted(rows, key=lambda row: (row['device_id'], row['image_id']))
    groups = {}
    for row in rows:
        groups.setdefault(row['device_id'], []).append(row)
    rng = random.Random(f'{SEED}:{salt}')
    devices = sorted(groups)
    rng.shuffle(devices)
    for group in groups.values():
        rng.shuffle(group)
    return [groups[device][index] for index in range(max(map(len, groups.values()), default=0))
            for device in devices if index < len(groups[device])]


def variants(originals, original_metadata, tool, by_parent):
    rows, verification, failures = [], [], []
    known = {row['current_sha256'] for row in originals}
    prior_rows = load(MANIFEST, [])
    prior_evidence = load(OUT / 'manipulation_verification.json', {}).get('verified', [])
    prior_diff = {row['image_id']: row for row in prior_evidence}
    preserved = {(row['parent_id'], row['transformation_history'][0]['action']): row
                 for row in prior_rows if row['parent_id'] and row['image_id'] in prior_diff}
    previous_by_kind = {}
    for (parent_id, action), row in preserved.items():
        previous_by_kind.setdefault((row['split'], action), set()).add(parent_id)

    def preferred_order(parents, split, action):
        prior = previous_by_kind.get((split, action), set())
        return sorted(ordered_parents(parents, f'{split}:{action}'), key=lambda row: row['image_id'] not in prior)

    def add(parent, scenario, difficulty=None, matching=None):
        try:
            previous = preserved.get((parent['image_id'], scenario))
            if (previous and previous['original_sha256'] == parent['current_sha256']
                    and previous['split'] == parent['split'] and previous['difficulty'] == difficulty
                    and (scenario != 'social' or matching['sha256'] == previous['current_sha256'])):
                evidence = prior_diff[previous['image_id']]
                path = safe_file(ROOT, previous['relative_path'])
                if sha256_file(path) != previous['current_sha256'] or evidence['current_sha256'] != previous['current_sha256']:
                    raise ValueError('Biến thể đã xác minh có SHA-256 thay đổi')
                row, delta = previous, evidence['changes']
                if matching:
                    row['transformation_history'][0]['origin_verification'] = matching['origin_verification']
            else:
                row, delta = build_variant(parent, original_metadata[parent['image_id']], tool, scenario, difficulty, matching)
            if row['current_sha256'] in known:
                raise ValueError('Biến thể trùng SHA-256 với một dòng đã chọn')
        except (ValueError, OSError, ExifToolError) as error:
            failures.append(dict(parent_id=parent['image_id'], split=parent['split'],
                                 action=scenario, difficulty=difficulty, error=str(error)))
            return False
        rows.append(row)
        known.add(row['current_sha256'])
        verification.append(dict(image_id=row['image_id'], parent_id=row['parent_id'], split=row['split'],
                                 label=row['label'], scenario=row['scenario'], difficulty=row['difficulty'],
                                 modified_tags=row['modified_tags'], changes=delta,
                                 source_sha256=row['original_sha256'], current_sha256=row['current_sha256'],
                                 history=row['transformation_history']))
        return True

    for split in ('validation', 'test'):
        parents = [row for row in originals if row['split'] == split]
        for scenario in SCENARIOS:
            chosen = 0
            balance = dict.fromkeys(DIFFICULTIES, 0)
            for parent in preferred_order(parents, split, scenario):
                previous = preserved.get((parent['image_id'], scenario))
                difficulty = previous['difficulty'] if previous else min(balance, key=balance.__getitem__)
                if add(parent, scenario, difficulty):
                    balance[difficulty] += 1
                    chosen += 1
                if chosen == 50:
                    break
        for action in ('social', 'editor_export', 'resize', 'privacy_gps'):
            chosen = 0
            for parent in preferred_order(parents, split, action):
                matched = by_parent.get(parent['image_id'])
                if action == 'social' and matched is None:
                    continue
                if action == 'privacy_gps' and not any(key.startswith('EXIF:GPS:') for key in original_metadata[parent['image_id']]):
                    continue
                if add(parent, action, matching=matched if action == 'social' else None):
                    chosen += 1
                if chosen == 25:
                    break
    return rows, verification, failures


def build(no_variants=False):
    plan, pilot = load(PLAN), load(PILOT)
    if plan is None:
        raise FileNotFoundError('Chưa có kế hoạch VISION. Chạy scripts.collect_vision trước.')
    ledger = load(LEDGER, {})
    self_rows, rejected_intake = self_plan(SELF)
    originals_requested = sources(plan, pilot, ledger, self_rows)
    tool = executable_path()
    starting, initial_metadata = inspect(originals_requested, tool)
    originals, excluded, seen = [], [], set()
    for row in originals_requested:
        image_id = row['image_id']
        record, check = initial_metadata.get(image_id), starting[image_id]
        digest = check['after_sha256']
        if record is None or digest in seen:
            excluded.append(dict(image_id=image_id, duplicate=bool(record), errors=check['errors']))
            continue
        seen.add(digest)
        originals.append(as_original(row, record, digest))
    approved_social, social_audit = survey_social(originals, load(SOCIAL_LEDGER, {}))
    write_json(OUT / 'social_origin_verification.json', social_audit)
    derived, verification, failures = ([], [], []) if no_variants else variants(
        originals, initial_metadata, tool, approved_social)
    final = originals + derived
    ending, final_metadata = inspect(final, tool)
    not_read = sorted(set(ending) - set(final_metadata))
    changes = sorted(row['image_id'] for row in originals if ending[row['image_id']]['after_sha256'] !=
                     starting[row['image_id']]['before_sha256'])
    leakage = audit(final, pilot, final_metadata, official=True)
    leakage.update(scene_proxies(final, final_metadata))
    # Lưu cả bản ghi bị lỗi để báo cáo và tránh tuyên bố đạt trên dữ liệu thiếu.
    write_json(MANIFEST, final)
    write_json(STAGE / 'metadata_json/milestone_b_metadata.json', final_metadata)
    write_json(OUT / 'dataset_integrity_report.json', dict(
        status='FAIL' if not_read or changes or any(not item['duplicate'] for item in excluded) else 'PASS',
        exiftool_version=version(tool), source_checks_before=starting, final_checks=ending,
        changed_sources=changes, unreadable=not_read, excluded=excluded))
    write_json(OUT / 'manipulation_verification.json', dict(verified=verification, failures=failures))
    write_json(OUT / 'dataset_split_audit.json', dict(leakage, rejected_self_intake=rejected_intake))
    print(f'{len(originals)} JPEG nguồn, {len(derived)} biến thể được xác minh, {len(failures)} trường hợp tạo bị loại.')
    return int(bool(not_read or changes or leakage['errors']))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--no-variants', action='store_true')
    args = parser.parse_args()
    return build(args.no_variants)


if __name__ == '__main__':
    raise SystemExit(main())

