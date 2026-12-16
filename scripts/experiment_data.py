"""Đóng băng phân vùng và đọc lại chứng cứ cho thực nghiệm."""

import hashlib
import json
import time
from pathlib import Path
from time import perf_counter

from core.exiftool import (check_metadata_consistency, executable_path, extract_metadata_batch,
                           validate_readable_jpeg, version)
from core.isolation_forest import extract_features
from core.sha256 import sha256_file
from scripts.build_stage_b import MANIFEST, OUT, PILOT, ROOT
from core.dataset_partition import audit
from scripts.survey_metadata import write_json

EVIDENCE = ROOT / 'outputs/final_evidence'
FROZEN = EVIDENCE / 'dataset/manifest_frozen.json'


def make_layout():
    for name in ('dataset', 'metadata', 'integrity', 'features', 'training', 'evaluation', 'charts',
                 'screenshots', 'reports', 'logs'):
        (EVIDENCE / name).mkdir(parents=True, exist_ok=True)


def natural_labels(rows):
    return {row['label'] for row in rows}


def freeze_dataset():
    make_layout()
    test_audit = OUT / 'quality_control/snapshot_summary.json'
    if FROZEN.exists():
        raw = FROZEN.read_bytes()
        receipt = json.loads(FROZEN.with_name('freeze_receipt.json').read_text(encoding='utf-8'))
        if hashlib.sha256(raw).hexdigest() != receipt['sha256']:
            raise ValueError('Manifest đã đóng băng bị thay đổi.')
        return json.loads(raw), receipt['sha256']
    original = MANIFEST.read_bytes()
    rows = json.loads(original)
    pilot = json.loads(PILOT.read_text(encoding='utf-8'))
    summary = audit(rows, pilot, {}, root=ROOT, official=True)
    if summary['errors']:
        raise ValueError(f'Không thể đóng băng manifest: {summary["errors"]}')
    for split in ('train', 'validation', 'test'):
        actual = [row for row in rows if row['split'] == split]
        wanted = {'original'} if split == 'train' else {'original', 'manipulated', 'benign_processed'}
        if natural_labels(actual) != wanted:
            raise ValueError(f'Phân vùng {split} chưa đủ nhãn theo thiết kế.')
    sha = hashlib.sha256(original).hexdigest()
    qc = json.loads(test_audit.read_text(encoding='utf-8'))
    if qc['manifest_sha256'] != sha:
        raise ValueError('Manifest hiện tại chưa có kiểm toán SHA-256 và pHash tương ứng. Chạy QC trước khi đóng băng.')
    if qc['integrity'] != 'PASS' or qc['cross_split_confirmed'] or qc['near_review_pending']:
        raise ValueError('Snapshot chưa qua điều kiện toàn vẹn và rà soát pHash.')
    controls_path = OUT / 'quality_control/rewrite_control_manifest.json'
    controls = json.loads(controls_path.read_text(encoding='utf-8'))
    reference = {row['image_id']: row for row in rows}
    controls = [row for row in controls if row['status'] == 'verified_rewrite' and row['parent_id'] in reference
                and row['source_sha256'] == reference[row['parent_id']]['current_sha256']
                and reference[row['parent_id']]['split'] == row['split']]
    if MANIFEST.read_bytes() != original:
        raise ValueError('Lô dữ liệu mới vừa được công bố. Kiểm toán lô mới rồi đóng băng.')
    with FROZEN.open('xb') as stream:
        stream.write(original)
    write_json(FROZEN.with_name('freeze_receipt.json'), dict(sha256=sha, images=len(rows), audit=summary,
                                                           quality_snapshot=qc, frozen_ns=time.time_ns()))
    write_json(FROZEN.with_name('rewrite_controls.json'), controls)
    return rows, sha


def read_evidence(rows, executable):
    prepared, extracted, errors = {}, {}, []
    timings = dict(format=[], sha_before=[], exiftool_batches=[], features=[], sha_after=[])
    for row in rows:
        path = (ROOT / row['relative_path']).resolve()
        if not path.is_relative_to(ROOT):
            raise ValueError(f"Ảnh nằm ngoài dự án: {row['image_id']}")
        try:
            started = perf_counter()
            validate_readable_jpeg(path)
            timings['format'].append(perf_counter() - started)
            started = perf_counter()
            digest = sha256_file(path)
            timings['sha_before'].append(perf_counter() - started)
            if digest != row['current_sha256']:
                raise ValueError('SHA-256 khác manifest đã đóng băng')
            prepared[row['image_id']] = (path, digest)
        except (ValueError, OSError, SyntaxError) as error:
            errors.append(dict(image_id=row['image_id'], error=str(error)))
    eligible = [row for row in rows if row['image_id'] in prepared]
    for offset in range(0, len(eligible), 20):
        batch = eligible[offset:offset + 20]
        paths = [prepared[row['image_id']][0] for row in batch]
        started = perf_counter()
        records = extract_metadata_batch(paths, executable, 120)
        timings['exiftool_batches'].append(dict(images=len(paths), seconds=perf_counter() - started))
        for row, path in zip(batch, paths):
            raw = records.get(path)
            if raw is None or any(key.rsplit(':', 1)[-1] == 'Error' for key in raw):
                errors.append(dict(image_id=row['image_id'], error='ExifTool không đọc được JPEG'))
                continue
            started = perf_counter()
            features = extract_features(raw)
            timings['features'].append(perf_counter() - started)
            extracted[row['image_id']] = dict(features=features, metadata=raw,
                                             rules=check_metadata_consistency(raw))
    return extracted, prepared, timings, errors


def verify_after(rows, prepared, timings, errors, output=None):
    checks = {}
    for row in rows:
        identity = row['image_id']
        if identity not in prepared:
            continue
        path, before = prepared[identity]
        started = perf_counter()
        try:
            after = sha256_file(path)
        except OSError as error:
            errors.append(dict(image_id=identity, error=str(error)))
            after = None
        timings['sha_after'].append(perf_counter() - started)
        checks[identity] = dict(before=before, after=after, equal=(before == after))
    totals = dict(images=len(rows), equal=sum(row['equal'] for row in checks.values()),
                  changed=sum(row['after'] is not None and not row['equal'] for row in checks.values()),
                  unverified=len(rows) - sum(row['after'] is not None for row in checks.values()),
                  failed=len(errors))
    write_json(output or EVIDENCE / 'integrity/sha256_experiment.json', dict(totals=totals, checks=checks, errors=errors))
    return totals

