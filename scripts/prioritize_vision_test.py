"""Reorder the current VISION queue without starting an extra downloader."""

from collections import Counter, defaultdict, deque
from datetime import datetime, timezone

from scripts.collect_vision import LEDGER, PLAN, ROOT, load
from scripts.experiment_data import FROZEN
from scripts.survey_metadata import write_json
from scripts.v2_dataset import MANIFEST as V2
from scripts.v3_dataset import MANIFEST as V3, serial

OUT = ROOT / 'outputs/v3_acceptance'
PRIORITY_LIMIT = 64


def prioritize(plan, ledger, historical):
    completed = {image for image, record in ledger.items() if record['status'] == 'downloaded'}
    referenced = defaultdict(set)
    historical_ids = set()
    for row in historical:
        if row['label'] == 'original':
            historical_ids.add(row['image_id'])
            referenced[row['device_id']].add(serial(row))
    buckets = defaultdict(deque)
    for row in plan['rows']:
        image = row['image_id']
        if (row['split'] == 'test' and image not in completed and image not in historical_ids
                and all(abs(serial(row)-known) > 2 for known in referenced[row['device_id']])):
            buckets[row['device_id']].append(row)
    first = []
    while any(buckets.values()) and len(first) < PRIORITY_LIMIT:
        for key in sorted(buckets):
            if buckets[key] and len(first) < PRIORITY_LIMIT:
                first.append(buckets[key].popleft())
    promoted = {row['image_id'] for row in first}
    # Three test candidates then one from the ordinary queue while it is available.
    remaining = deque(row for row in plan['rows'] if row['image_id'] not in promoted)
    active, completed_rows = deque(), []
    for row in remaining:
        if row['image_id'] in completed:
            completed_rows.append(row)
        else:
            active.append(row)
    ordered = []
    for offset in range(0, len(first), 3):
        ordered.extend(first[offset:offset+3])
        if active:
            ordered.append(active.popleft())
    expanded = dict(plan, rows=completed_rows + ordered + list(active))
    assert len(expanded['rows']) == len(plan['rows'])
    assert {row['image_id']: row for row in expanded['rows']} == {row['image_id']: row for row in plan['rows']}
    return expanded, first


def main():
    plan = load(PLAN)
    ledger = load(LEDGER, {})
    history = load(FROZEN) + load(V2) + load(V3)
    updated, priority = prioritize(plan, ledger, history)
    stamp = datetime.now(timezone.utc).isoformat()
    if PLAN.exists() and load(PLAN) == plan:
        if not (OUT / 'vision_plan_before_priority.json').exists():
            write_json(OUT / 'vision_plan_before_priority.json', plan)
        write_json(PLAN, updated)
        write_json(OUT / 'queue_priority.json', dict(updated_at=stamp, promoted=len(priority),
                    devices=dict(Counter(row['device_id'] for row in priority)), target=len(updated['rows']),
                    starts_process=False))
    else:
        raise RuntimeError('Kế hoạch vừa đổi; không ghi đè')


if __name__ == '__main__':
    main()
