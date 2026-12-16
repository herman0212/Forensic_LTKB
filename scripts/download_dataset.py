"""Tải mẫu cân bằng từ các thư mục ảnh gốc VISION."""

import hashlib
import json
import random
import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from http.client import HTTPException
from pathlib import Path
from threading import Event
from urllib.error import HTTPError
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
BASE = 'https://lesc.dinfo.unifi.it/VISION/dataset/'
DEVICES = ('D01', 'D03', 'D04', 'D06', 'D07', 'D12', 'D17', 'D23', 'D24', 'D25')
SEED = 2017
PILOT = ROOT / 'dataset/pilot'
LOG = ROOT / 'outputs/stage2/logs/vision_download.json'
LOCAL_ZONE = timezone(timedelta(hours=7))


def get(url, limit):
    with urlopen(url, timeout=45) as response:
        if response.geturl() != url or response.status != 200:
            raise ValueError('URL phản hồi ngoài địa chỉ dự kiến')
        data = response.read(limit + 1)
        if len(data) > limit:
            raise ValueError('Phản hồi vượt quá giới hạn')
        length = response.headers.get('Content-Length')
        if length is not None and len(data) != int(length):
            raise ValueError('Tải thiếu byte so với Content-Length')
        return data


def download(device, url, previous, limited):
    path = PILOT / device / url.rsplit('/', 1)[-1]
    checked = datetime.now(LOCAL_ZONE).isoformat()
    try:
        if path.exists() and previous.get('status') in {'downloaded', 'verified_existing'}:
            with path.open('rb') as stream:
                digest = hashlib.file_digest(stream, 'sha256').hexdigest()
            if path.stat().st_size != previous['bytes'] or (previous.get('sha256') not in (None, digest)):
                raise ValueError('Bản đã lưu không khớp kích thước hoặc SHA-256 trong nhật ký')
            return dict(previous, status='verified_existing', sha256=digest, checked_at=checked,
                        collected_at=previous.get('collected_at', previous['checked_at']))
        if limited.is_set():
            return dict(device=device, url=url, status='deferred', error='Tạm dừng do HTTP 429', checked_at=checked)
        data = get(url, 32 * 1024**2)
        if not data.startswith(b'\xff\xd8\xff'):
            raise ValueError('Phản hồi thiếu chữ ký JPEG')
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            if path.read_bytes() != data:
                raise ValueError('Tệp đã lưu khác phản hồi hiện tại')
            status = 'verified_existing'
        else:
            temp = path.with_suffix('.part')
            temp.write_bytes(data)
            temp.rename(path)
            status = 'downloaded'
        return dict(device=device, url=url, relative_path=path.relative_to(ROOT).as_posix(),
                    status=status, bytes=len(data), sha256=hashlib.sha256(data).hexdigest(),
                    collected_at=checked, checked_at=datetime.now(LOCAL_ZONE).isoformat())
    except HTTPError as error:
        if error.code == 429:
            limited.set()
        return dict(device=device, url=url, status='error', error=str(error),
                    http_status=error.code, retry_after=error.headers.get('Retry-After'), checked_at=checked)
    except (OSError, ValueError, HTTPException) as error:
        return dict(device=device, url=url, status='error', error=str(error), checked_at=checked)


def select(item):
    device, folder = item
    directory = BASE + folder + '/images/nat/'
    try:
        index = get(directory, 4 * 1024**2).decode('utf-8')
        names = sorted(set(re.findall(r'href="(' + device + r'_I_nat_\d+\.(?:jpg|jpeg))"', index, re.I)))
        return [(device, directory + name) for name in random.Random(SEED + int(device[1:])).sample(names, 10)], None
    except (OSError, ValueError, HTTPException) as error:
        return [], dict(device=device, url=directory, status='error', error=str(error))


def checkpoint(records):
    LOG.parent.mkdir(parents=True, exist_ok=True)
    temp = LOG.with_suffix('.tmp')
    temp.write_text(json.dumps(dict(seed=SEED, records=list(records.values())), ensure_ascii=False, indent=2), encoding='utf-8')
    temp.replace(LOG)


def main():
    previous = json.loads(LOG.read_text(encoding='utf-8'))['records'] if LOG.exists() else []
    records = {row['url']: row for row in previous}
    selected = [(row['device'], row['url']) for row in previous if '/images/nat/' in row['url']
                and row['url'].lower().endswith(('.jpg', '.jpeg'))]
    if len(selected) != 100:
        index = get(BASE, 128 * 1024).decode('utf-8')
        folders = {name[:3]: name for name in re.findall(r'href="(D\d{2}_[A-Za-z0-9_-]+)/"', index)}
        for device in DEVICES:
            if device not in folders:
                print(f'Thiếu thư mục thiết bị {device}', flush=True)
                continue
            files, error = select((device, folders[device]))
            if error:
                print(error, flush=True)
            for _, url in files:
                records.setdefault(url, dict(device=device, url=url, status='planned'))
        selected = [(row['device'], row['url']) for row in records.values() if row['url'].lower().endswith(('.jpg', '.jpeg'))]
        checkpoint(records)
    order = Counter()
    coverage = Counter(row['device'] for row in records.values() if row['status'] in {'downloaded', 'verified_existing'})
    queue = []
    for device, url in selected:
        # Nhật ký cũ là dữ liệu cục bộ. Chỉ tiếp tục URL VISION hợp lệ.
        if not re.fullmatch(re.escape(BASE) + device + r'_[A-Za-z0-9_-]+/images/nat/'
                            + device + r'_I_nat_\d+\.(?:jpg|jpeg)', url, re.I):
            raise ValueError('URL ảnh không thuộc thư mục VISION gốc')
        previous = records[url]
        already_saved = previous['status'] in {'downloaded', 'verified_existing'}
        priority = -1 if already_saved else coverage[device] + order[device]
        queue.append((priority, device, url, previous))
        if not already_saved:
            order[device] += 1
    limited = Event()
    with ThreadPoolExecutor(max_workers=2) as pool:
        pending = [pool.submit(download, device, url, previous, limited)
                   for _, device, url, previous in sorted(queue)]
        for job in as_completed(pending):
            record = job.result()
            url = record['url']
            if record['status'] == 'deferred' and records[url]['status'] != 'planned':
                continue
            records[url] = record
            print(record['status'], url, record.get('error', ''), flush=True)
            checkpoint(records)
    return int(len(selected) != 100 or any(row['status'] not in {'downloaded', 'verified_existing'} for row in records.values()))


if __name__ == '__main__':
    raise SystemExit(main())
