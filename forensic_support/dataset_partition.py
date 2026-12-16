"""Quy ước nguồn và kiểm tra rò rỉ dữ liệu Mốc B."""

import random
from collections import Counter, defaultdict
from pathlib import Path

from core.metadata_survey import timestamp
from scripts.collect_vision import ROOT, SEED, VISION_TARGET
from scripts.validate_dataset import validate

TARGETS = {'train': {'original': 800, 'manipulated': 0, 'benign_processed': 0},
           'validation': {'original': 200, 'manipulated': 300, 'benign_processed': 100},
           'test': {'original': 200, 'manipulated': 300, 'benign_processed': 100}}
SELF_TARGET = {'train': 200, 'validation': 50, 'test': 50}


def self_plan(directory):
    groups = defaultdict(list)
    rejected = []
    for path in sorted(directory.rglob('*')):
        if not path.is_file() or path.suffix.lower() not in {'.jpg', '.jpeg'}:
            continue
        relative = path.relative_to(directory)
        if len(relative.parts) < 3:
            rejected.append(relative.as_posix())
            continue
        # Thư mục cấp một do người cung cấp đặt là mã máy vật lý.
        groups[relative.parts[0]].append(path)
    group_order = sorted(groups)
    random.Random(SEED).shuffle(group_order)
    rows = []
    counts = Counter()
    for device in sorted(group_order, key=lambda name: -len(groups[name])):
        split = max(SELF_TARGET, key=lambda name: (SELF_TARGET[name] - counts[name]) / SELF_TARGET[name])
        paths = groups[device][:max(0, SELF_TARGET[split] - counts[split])]
        for path in paths:
            relative = path.relative_to(ROOT).as_posix()
            rows.append(dict(image_id='SELF_' + path.relative_to(directory).with_suffix('').as_posix().replace('/', '__'),
                             relative_path=relative, source='self_captured', source_url=None,
                             device_id='SELF_' + device, split=split))
        counts[split] += len(paths)
    return rows, rejected


def audit(entries, pilot, metadata, root=None, official=False):
    errors, duplicate_hashes = validate(entries, root, official)
    if duplicate_hashes:
        errors.append('Còn SHA-256 trùng trong manifest')
    pilot_ids = {row['image_id'] for row in pilot}
    pilot_hashes = {row['current_sha256'] for row in pilot}
    origin_by_device = defaultdict(set)
    headline = {split: dict.fromkeys(TARGETS[split], 0) for split in TARGETS}
    origins = defaultdict(Counter)
    pair_examples = []
    by_minute = defaultdict(set)
    unseen_devices = {}
    for row in entries:
        if row['split'] not in TARGETS:
            errors.append(f"{row['image_id']} chưa có phân vùng")
            continue
        if row['split'] == 'test' and (row['image_id'] in pilot_ids or row['parent_id'] in pilot_ids
                                       or row['current_sha256'] in pilot_hashes or row['original_sha256'] in pilot_hashes):
            errors.append(f"Rò rỉ pilot vào Final Test: {row['image_id']}")
        headline[row['split']][row['label']] += 1
        if row['label'] != 'original':
            continue
        origins[row['split']][row['source']] += 1
        origin_by_device[row['device_id']].add(row['split'])
        record = metadata.get(row['image_id'], {})
        capture = timestamp(record, 'DateTimeOriginal', 'OffsetTimeOriginal')
        if capture and capture.tzinfo is not None:
            utc_minute = int(capture.timestamp() // 60)
            by_minute[utc_minute].add(row['split'])
    for device, splits in origin_by_device.items():
        if len(splits) > 1:
            errors.append(f'Có mã thiết bị nguồn xuất hiện tại nhiều phân vùng: {device}')
    pair_examples = [minute for minute, splits in by_minute.items() if len(splits) > 1]
    shared_minutes = 0
    for minute, splits in by_minute.items():
        if len(splits | by_minute.get(minute + 1, set())) > 1 and minute + 1 in by_minute:
            shared_minutes += 1
    train_models = {model_key(row) for row in entries if row['split'] == 'train' and row['label'] == 'original'}
    unseen_devices = sorted({row['device_id'] for row in entries
                             if row['split'] == 'test' and row['label'] == 'original'
                             and model_key(row) != ('', '') and model_key(row) not in train_models})
    criteria = official and headline == TARGETS and all(
        origins[split].get('VISION', 0) == VISION_TARGET[split]
        and origins[split].get('self_captured', 0) == SELF_TARGET[split] for split in TARGETS)
    return dict(errors=errors, duplicate_sha256=duplicate_hashes, labels=headline,
                original_sources={split: dict(origins[split]) for split in TARGETS}, target=TARGETS,
                complete_counts=criteria, unseen_model_test_devices=unseen_devices,
                cross_split_utc_minutes=len(pair_examples), adjacent_utc_minutes_cross_split=shared_minutes,
                utc_eligible_originals=sum(timestamp(metadata.get(row['image_id'], {}), 'DateTimeOriginal',
                                                     'OffsetTimeOriginal') is not None and
                                           row['image_id'] in metadata and
                                           (value := timestamp(metadata[row['image_id']], 'DateTimeOriginal',
                                                               'OffsetTimeOriginal')).tzinfo is not None
                                           for row in entries if row['label'] == 'original'))


def model_key(row):
    return tuple((row[key] or '').strip().casefold() for key in ('device_make', 'device_model'))

