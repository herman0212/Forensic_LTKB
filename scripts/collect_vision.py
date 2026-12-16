"""Lập danh sách VISION cố định và tiếp tục thu JPEG gốc theo từng thiết bị."""

import argparse
import json
import random
import re
import time
from collections import Counter, defaultdict, deque
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from http.client import HTTPException
from pathlib import Path
from threading import Event
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from core.format_validator import validate_jpeg
from core.integrity import sha256_file
from scripts.download_dataset import BASE, LOCAL_ZONE, ROOT, SEED
from scripts.survey_metadata import write_json

PILOT = ROOT / 'dataset/manifests/pilot_manifest.json'
OUT = ROOT / 'outputs/stage2/milestone_b'
CATALOG = 'https://lesc.dinfo.unifi.it/VISION/VISION_base_files.txt'
PLAN = OUT / 'vision_plan.json'
LEDGER = OUT / 'vision_collection.json'
SOCIAL_LEDGER = OUT / 'vision_social.json'
NATIVE = re.compile(r'(D\d{2}_[A-Za-z0-9_-]+)/images/nat/(D\d{2}_I_nat_\d+\.jpe?g)', re.I)
VISION_TARGET = {'train': 600, 'validation': 150, 'test': 150}
LICENSE = 'https://creativecommons.org/licenses/by-sa/4.0/'


def load(path, fallback=None):
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else fallback


def groups_by_device(folders, pilot_devices):
    aliases = defaultdict(list)
    for device, folder in sorted(folders.items()):
        aliases[folder.split('_', 1)[1].casefold()].append(device)
    result = {device: 'train' for devices in aliases.values() if pilot_devices.intersection(devices)
              for device in devices}
    remaining = [devices for devices in aliases.values() if not any(device in result for device in devices)]
    random.Random(SEED).shuffle(remaining)
    for split in ('test', 'validation'):
        for _ in range(6):
            for device in remaining.pop():
                result[device] = split
    for devices in remaining:
        result.update(dict.fromkeys(devices, 'train'))
    return result


def make_plan(catalog, pilot):
    folders = {}
    names = defaultdict(set)
    for folder, name in NATIVE.findall(catalog):
        device = folder[:3]
        if name[:3] == device:
            folders[device] = folder
            names[device].add(name)
    if len(folders) != 35:
        raise ValueError(f'Danh mục VISION có {len(folders)} thiết bị nhận diện được, cần 35')
    mapping = groups_by_device(folders, {row['device_id'] for row in pilot})
    existing = {row['image_id'] for row in pilot}
    queues = {}
    for split, target in VISION_TARGET.items():
        devices = sorted(device for device in names if mapping[device] == split)
        device_queues = {}
        coverage = Counter(row['device_id'] for row in pilot)
        for device in devices:
            eligible = sorted(name for name in names[device] if Path(name).stem not in existing)
            random.Random(SEED + int(device[1:])).shuffle(eligible)
            device_queues[device] = deque(eligible)
        rows = deque()
        remaining = target - (len(pilot) if split == 'train' else 0)
        for _ in range(remaining):
            available = [device for device in devices if device_queues[device]]
            if not available:
                raise ValueError(f'Không đủ ảnh trong danh mục cho {split}')
            device = min(available, key=lambda item: (coverage[item], item))
            name = device_queues[device].popleft()
            coverage[device] += 1
            rows.append(dict(image_id=Path(name).stem, device_id=device, split=split,
                             url=f'{BASE}{folders[device]}/images/nat/{name}',
                             relative_path=f'dataset/source/vision/{device}/{name}'))
        queues[split] = rows
    ordered = []
    # Thu sớm một phần nhỏ của hai tập đánh giá để kiểm chứng pipeline đối chứng.
    for _ in range(20):
        for split in ('validation', 'test'):
            ordered.append(queues[split].popleft())
    while any(queues.values()):
        for split in ('train', 'train', 'train', 'train', 'validation', 'test'):
            if queues[split]:
                ordered.append(queues[split].popleft())
    return dict(seed=SEED, catalog=CATALOG, license=LICENSE, devices=mapping, rows=ordered)


def create_plan():
    if PLAN.exists():
        return load(PLAN)
    from scripts.download_dataset import get
    catalog = get(CATALOG, 4 * 1024**2).decode('utf-8-sig')
    plan = make_plan(catalog, load(PILOT))
    write_json(PLAN, plan)
    return plan


BYTE_LIMIT = 32 * 1024**2


def stable_validator(headers):
    etag = headers.get('ETag', '')
    if etag.startswith('"') and etag.endswith('"'):
        return etag
    modified, observed = headers.get('Last-Modified'), headers.get('Date')
    if modified and observed:
        try:
            if (parsedate_to_datetime(observed) - parsedate_to_datetime(modified)).total_seconds() >= 60:
                return modified
        except (TypeError, ValueError, OverflowError):
            pass
    return None


def transfer(url, partial, checkpoint, opener):
    previous = load(checkpoint, {}) if partial.is_file() else {}
    current_bytes = partial.stat().st_size if partial.is_file() else 0
    offset = (current_bytes if previous.get('url') == url and previous.get('validator')
              and 0 < current_bytes < previous.get('total', 0) <= BYTE_LIMIT else 0)
    request = (Request(url, headers={'Range': f'bytes={offset}-', 'If-Range': previous['validator']})
               if offset else url)
    with opener(request, timeout=65) as response:
        if response.geturl() != url or response.status not in (200, 206):
            raise ValueError('Phản hồi ngoài URL HTTPS đã đăng ký')
        validator = stable_validator(response.headers)
        expected = int(response.headers.get('Content-Length', 0))
        if response.status == 206:
            match = re.fullmatch(r'bytes (\d+)-(\d+)/(\d+)', response.headers.get('Content-Range', ''))
            if not offset or not match or validator != previous.get('validator'):
                raise ValueError('Range không có biên nhận khớp phiên bản')
            begin, end, total = map(int, match.groups())
            if (begin != offset or total != previous['total'] or end != total-1
                    or (expected and expected != total-offset)):
                raise ValueError('Content-Range không khớp biên nhận')
        else:
            offset, total = 0, expected
        if total > BYTE_LIMIT:
            raise ValueError('JPEG vượt giới hạn 32 MiB')
        # Truncate safely before publishing the checkpoint for a new representation.
        with partial.open('ab' if offset else 'wb') as stream:
            write_json(checkpoint, dict(url=url, validator=validator, total=total))
            length = offset
            for block in iter(lambda: response.read(128 * 1024), b''):
                length += len(block)
                if length > BYTE_LIMIT:
                    raise ValueError('JPEG vượt giới hạn 32 MiB')
                stream.write(block)
            if total and length != total:
                raise OSError('JPEG tải thiếu byte')
    return length, offset


def retry_after_seconds(records, current=None):
    current = current or datetime.now(timezone.utc)
    remaining = 0.0
    for row in records.values():
        if row.get('http_status') not in (429, 503) or not row.get('checked_at'):
            continue
        try:
            checked = datetime.fromisoformat(row['checked_at'])
            raw = row.get('retry_after')
            if raw and raw.isdecimal():
                seconds = int(raw) - (current-checked).total_seconds()
            elif raw:
                seconds = (parsedate_to_datetime(raw) - current).total_seconds()
            elif row['http_status'] == 429:
                seconds = 120 - (current-checked).total_seconds()
            else:
                continue
            remaining = max(remaining, seconds)
        except (TypeError, ValueError, OverflowError):
            continue
    return remaining


def collect_one(row, previous, stop, opener=urlopen):
    path = ROOT / row['relative_path']
    if previous and previous.get('status') == 'downloaded':
        if path.is_file() and sha256_file(path) == previous['sha256']:
            return previous
        return dict(row, status='error', error='Ảnh đã thu bị thiếu hoặc sai SHA-256')
    headers = {'license': LICENSE, 'checked_at': datetime.now(LOCAL_ZONE).isoformat()}
    partial = path.with_suffix('.part')
    receipt = path.with_suffix('.receipt.json')
    checkpoint = path.with_suffix('.part.json')
    started = time.perf_counter()
    for attempt in range(2):
        if stop.is_set():
            return dict(row, **headers, status='deferred', error='Tạm dừng do HTTP 429')
        try:
            if path.exists():
                # Phục hồi trường hợp tiến trình dừng sau khi đổi tên và trước khi ghi nhật ký.
                validate_jpeg(path)
                saved = load(receipt, {})
                digest = sha256_file(path)
                if saved.get('url') != row['url'] or saved.get('sha256') != digest:
                    raise ValueError('Existing file has no matching source and hash receipt')
                return dict(row, **headers, status='downloaded', sha256=digest,
                            bytes=path.stat().st_size, recovered=True)
            path.parent.mkdir(parents=True, exist_ok=True)
            length, offset = transfer(row['url'], partial, checkpoint, opener)
            validate_jpeg(partial)
            digest = sha256_file(partial)
            write_json(receipt, dict(url=row['url'], sha256=digest, bytes=length))
            partial.rename(path)
            return dict(row, **headers, status='downloaded', sha256=digest, bytes=length,
                        resumed_bytes=offset, seconds=round(time.perf_counter()-started, 3), attempts=attempt+1)
        except HTTPError as error:
            if error.code == 429 or (error.code == 503 and error.headers.get('Retry-After')):
                stop.set()
                return dict(row, **headers, status='error', http_status=error.code,
                            retry_after=error.headers.get('Retry-After'), error=str(error))
            if error.code == 416 and not attempt:
                write_json(checkpoint, {})
                continue
            if error.code < 500 or attempt:
                return dict(row, **headers, status='error', http_status=error.code, error=str(error))
        except (OSError, HTTPException, ValueError) as error:
            if attempt or isinstance(error, ValueError):
                return dict(row, **headers, status='error', error=str(error))
        time.sleep(6)
    raise AssertionError('Vòng lặp tải phải trả kết quả')


def collect(rows, ledger, limit=None, workers=2):
    records = load(ledger, {})
    delay = retry_after_seconds(dict(load(SOCIAL_LEDGER, {}), **records))
    if delay > 0:
        print(f'Đang giữ Retry-After của VISION, còn {delay:.0f} giây.', flush=True)
        return sum(records.get(row['image_id'], {}).get('status') == 'downloaded' for row in rows)
    pending = [row for row in rows if records.get(row['image_id'], {}).get('status') != 'downloaded']
    pending.sort(key=lambda row: records.get(row['image_id'], {}).get('status') == 'error')
    pending = pending[:limit]
    stop = Event()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        tasks = [pool.submit(collect_one, row, records.get(row['image_id']), stop) for row in pending]
        for task in as_completed(tasks):
            result = task.result()
            records[result['image_id']] = result
            write_json(ledger, records)
            if result['status'] != 'deferred':
                print(result['status'], result['image_id'], result.get('error', ''), flush=True)
    return sum(records.get(row['image_id'], {}).get('status') == 'downloaded' for row in rows)


def social_rows(parents):
    rows = []
    for split in ('validation', 'test'):
        eligible = sorted((row for row in parents if row['split'] == split and row['source'] == 'VISION'),
                          key=lambda row: row['image_id'])
        random.Random(SEED + len(split)).shuffle(eligible)
        for parent in eligible:
            folder, filename = NATIVE.search(parent['source_url']).groups()
            for suffix in ('FBH', 'FBL', 'WA'):
                name = filename.replace('_I_nat_', f'_I_nat{suffix}_')
                rows.append(dict(image_id=Path(name).stem, parent_id=parent['image_id'],
                                 split=split, variant=suffix, device_id=parent['device_id'],
                                 url=f'{BASE}{folder}/images/nat{suffix}/{name}',
                                 relative_path=f'dataset/source/vision_social/{parent["device_id"]}/{name}'))
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--limit', type=int)
    parser.add_argument('--workers', type=int, default=2, choices=(1, 2))
    parser.add_argument('--plan-only', action='store_true')
    parser.add_argument('--split', choices=tuple(VISION_TARGET))
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1:
        parser.error('Giới hạn phải dương')
    plan = create_plan()
    if args.plan_only:
        print(f'Đã lập kế hoạch {len(plan["rows"])} JPEG bổ sung.')
        return 0
    selected = [row for row in plan['rows'] if args.split is None or row['split'] == args.split]
    collect(selected, LEDGER, args.limit, args.workers)
    # The existing runner reaches this after all network workers for this batch have exited.
    if (ROOT / 'outputs/v3_acceptance/final_test_protocol.json').is_file():
        from scripts.accept_v3_final import after_vision_batch
        after_vision_batch()
    total = sum(row.get('status') == 'downloaded' for row in load(LEDGER, {}).values())
    print(f'Đã thu thêm {total}/{len(plan["rows"])} JPEG VISION, ngoài 100 ảnh pilot.')
    return int(args.limit is None and total != len(plan['rows']))


if __name__ == '__main__':
    raise SystemExit(main())

