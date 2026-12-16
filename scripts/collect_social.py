"""Thu bản VISION qua mạng xã hội có quan hệ định danh với ảnh native đã chia tập."""

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from threading import Event

from scripts.collect_vision import LEDGER, SOCIAL_LEDGER, collect_one, load, retry_after_seconds, social_rows
from scripts.build_stage_b import MANIFEST
from scripts.survey_metadata import write_json


def acquire(candidates, prior, stop):
    for row in candidates:
        result = collect_one(row, prior.get(row['image_id']), stop)
        if result['status'] == 'downloaded' or result.get('http_status') != 404:
            return result
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--limit', type=int, default=50)
    parser.add_argument('--workers', type=int, default=2, choices=(1,2))
    args = parser.parse_args()
    if args.limit < 1:
        parser.error('Giới hạn phải dương')
    originals = [row for row in load(MANIFEST, []) if row['label'] == 'original']
    candidates = {}
    for row in social_rows(originals):
        candidates.setdefault(row['parent_id'], []).append(row)
    records = load(SOCIAL_LEDGER, {})
    delay = retry_after_seconds(dict(load(LEDGER, {}), **records))
    if delay > 0:
        print(f'Đang giữ Retry-After của VISION, còn {delay:.0f} giây.', flush=True)
        return 1
    successes = [row for row in records.values() if row['status'] == 'downloaded']
    done = {row['parent_id'] for row in successes}
    unavailable = {row['parent_id'] for row in records.values() if row.get('http_status') == 404}
    # Ghép xen kẽ hai phân vùng để đợt thu nhỏ vẫn có đối chứng ở cả hai.
    buckets = {}
    for split in ('validation', 'test'):
        needed = max(0, 25 - sum(row['split'] == split for row in successes))
        eligible = [rows for key, rows in candidates.items() if key not in done | unavailable and rows[0]['split'] == split]
        buckets[split] = eligible[:needed]
    pending = []
    for index in range(max(map(len, buckets.values()), default=0)):
        pending.extend(rows[index] for rows in buckets.values() if index < len(rows))
    stop = Event()
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = [pool.submit(acquire, rows, records.copy(), stop) for rows in pending[:args.limit]]
        for future in as_completed(futures):
            result = future.result()
            records[result['image_id']] = result
            write_json(SOCIAL_LEDGER, records)
            print(result['status'], result['image_id'], result.get('error', ''), flush=True)
    print(f'Số bản mạng xã hội có nhật ký thành công: {sum(row["status"] == "downloaded" for row in records.values())}.')
    return int(stop.is_set())


if __name__ == '__main__':
    raise SystemExit(main())

