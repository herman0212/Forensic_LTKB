"""Append VISION URLs to the active plan without starting an image collector."""

import random
from collections import Counter, defaultdict, deque
from pathlib import Path

from scripts.collect_vision import BASE, CATALOG, NATIVE, PILOT, PLAN, SEED, load
from scripts.download_dataset import get
from scripts.survey_metadata import write_json

TARGETS = {'train': 760, 'validation': 220, 'test': 220}


def extend(plan, catalog, pilot):
    old = [*plan['rows']]
    occupied = {row['image_id'] for row in old + pilot}
    counts = Counter(row['device_id'] for row in old + pilot)
    folders, names = {}, defaultdict(set)
    for folder, name in NATIVE.findall(catalog):
        device = folder[:3]
        if device in plan['devices'] and name[:3] == device and Path(name).stem not in occupied:
            folders[device] = folder
            names[device].add(name)
    queues = {}
    for device, available in sorted(names.items()):
        items = sorted(available)
        random.Random(SEED + int(device[1:])).shuffle(items)
        queues[device] = deque(items)
    counts_by_split = Counter(row['split'] for row in old)
    counts_by_split['train'] += len(pilot)
    added = []
    while any(counts_by_split[split] < target for split, target in TARGETS.items()):
        for split in ('validation', 'test', 'train', 'train'):
            if counts_by_split[split] >= TARGETS[split]:
                continue
            eligible = [dev for dev, queue in queues.items() if queue and plan['devices'][dev] == split]
            if not eligible:
                raise ValueError(f'Không đủ URL VISION cho {split}')
            device = min(eligible, key=lambda dev: (counts[dev], dev))
            name = queues[device].popleft()
            added.append(dict(image_id=Path(name).stem, device_id=device, split=split,
                              url=f'{BASE}{folders[device]}/images/nat/{name}',
                              relative_path=f'dataset/source/vision/{device}/{name}'))
            counts[device] += 1
            counts_by_split[split] += 1
    return dict(plan, rows=old + added, v2_targets=TARGETS)


if __name__ == '__main__':
    plan = load(PLAN)
    if plan.get('v2_targets') != TARGETS:
        catalog = get(CATALOG, 4 * 1024**2).decode('utf-8-sig')
        expanded = extend(plan, catalog, load(PILOT))
        if load(PLAN) != plan:
            raise RuntimeError('Kế hoạch đổi trong lúc đọc danh mục')
        write_json(PLAN.with_name('vision_plan_v1.json'), plan)
        write_json(PLAN, expanded)
        print(f'Ke hoach {len(plan["rows"])} -> {len(expanded["rows"])} URL, khong khoi dong tien trinh tai.')
