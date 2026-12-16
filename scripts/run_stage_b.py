"""Điều phối một đợt thu dài, lưu tiến độ và cập nhật báo cáo theo lô."""

import argparse
import msvcrt
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

from scripts.collect_vision import LEDGER, OUT, PLAN, ROOT, SOCIAL_LEDGER, load
from scripts.survey_metadata import write_json

STATE = OUT / 'collection_run.json'


def completed(ledger):
    return sum(row['status'] == 'downloaded' for row in load(ledger, {}).values())


def run(module, *args):
    settings = dict(os.environ, PYTHONUTF8='1', MPLCONFIGDIR=str(ROOT / '.venv/matplotlib_cache'))
    settings.pop('PYTHONPATH', None)
    print(f'[{datetime.now().astimezone().isoformat(timespec="seconds")}] {module} {" ".join(args)}', flush=True)
    return subprocess.run([sys.executable, '-m', module, *args], cwd=ROOT, env=settings, check=False).returncode


def state(phase, note=''):
    plan = load(PLAN, {'rows': []})
    write_json(STATE, dict(pid=os.getpid(), updated_at=datetime.now().astimezone().isoformat(),
                          phase=phase, note=note, original_target=len(plan['rows']),
                          additional_native=completed(LEDGER), linked_social=completed(SOCIAL_LEDGER)))


def retry_delay(ledger, minimum=60):
    seconds = minimum
    for row in load(ledger, {}).values():
        if row.get('http_status') != 429:
            continue
        now = datetime.now(timezone.utc)
        checked = row.get('checked_at')
        if not checked or (now - datetime.fromisoformat(checked)).total_seconds() > 540:
            continue
        retry_after = row.get('retry_after')
        if retry_after:
            try:
                if retry_after.isdecimal():
                    requested = int(retry_after) - (now - datetime.fromisoformat(checked)).total_seconds()
                else:
                    requested = (parsedate_to_datetime(retry_after) - now).total_seconds()
                seconds = max(seconds, requested)
            except (TypeError, ValueError):
                pass
    return int(seconds)


def refresh():
    state('building')
    result = run('scripts.build_stage_b')
    if run('scripts.report_stage_b'):
        raise RuntimeError('Không tạo được báo cáo nghiệm thu')
    if result:
        audit = load(OUT / 'dataset_split_audit.json', {})
        integrity = load(OUT / 'dataset_integrity_report.json', {})
        errors = [error for error in audit.get('errors', []) if 'thiếu một hoặc nhiều nhãn' not in error]
        if integrity.get('status') != 'PASS' or errors:
            raise RuntimeError('Dừng vì kiểm toán dữ liệu phát hiện lỗi. Xem báo cáo.')


def check_disk():
    if shutil.disk_usage(ROOT).free < 2 * 1024**3:
        raise RuntimeError('Dự án còn dưới 2 GiB dung lượng trống. Dừng tải để bảo toàn dữ liệu.')


def record_tests():
    command = [sys.executable, '-m', 'pytest', '-ra']
    env = dict(os.environ, PYTHONUTF8='1')
    env.pop('PYTHONPATH', None)
    result = subprocess.run(command, cwd=ROOT, env=env, capture_output=True, text=True,
                            encoding='utf-8', errors='replace', timeout=240)
    (OUT / 'pytest.txt').write_text(result.stdout + result.stderr, encoding='utf-8')
    return result.returncode


def work():
    stagnant = 0
    batch = '24'
    while True:
        plan = load(PLAN, {'rows': []})
        before = completed(LEDGER)
        if plan['rows'] and before == len(plan['rows']):
            break
        check_disk()
        wait_seconds = retry_delay(LEDGER, 0)
        if wait_seconds:
            state('backoff', 'Tôn trọng Retry-After từ máy chủ.')
            time.sleep(wait_seconds)
        state('downloading_vision')
        run('scripts.collect_vision', '--limit', batch)
        batch = '64'
        after = completed(LEDGER)
        stagnant = stagnant + 1 if before == after else 0
        if stagnant == 3:
            refresh()
            state('paused', 'Ba lượt tải không có thêm ảnh. Cần kiểm tra máy chủ và nhật ký.')
            return 1
        if before == after:
            state('backoff', 'Chờ máy chủ trước khi thử lại.')
            time.sleep(retry_delay(LEDGER, 60 * 2**stagnant))
            continue
        refresh()
        state('linking_social')
        if run('scripts.collect_social', '--limit', '12'):
            state('backoff', 'Lùi thời điểm tải bản mạng xã hội theo phản hồi máy chủ.')
            time.sleep(retry_delay(SOCIAL_LEDGER))
    refresh()
    for _ in range(3):
        previous = completed(SOCIAL_LEDGER)
        if previous >= 50:
            break
        state('linking_social')
        result = run('scripts.collect_social')
        if result:
            state('backoff', 'Chờ nguồn trước khi thử lại bản đối chứng mạng xã hội.')
            time.sleep(retry_delay(SOCIAL_LEDGER))
        elif previous == completed(SOCIAL_LEDGER):
            break
    state('testing')
    test_result = record_tests()
    refresh()
    if test_result:
        state('paused', 'Lượt pytest cuối còn lỗi.')
        return test_result
    state('finished_collection', 'Đối chiếu báo cáo mới nhất với các mục tiêu và ảnh tự chụp còn thiếu.')
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--refresh-only', action='store_true')
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    with (OUT / 'collection.lock').open('a+b') as lock:
        lock.seek(0)
        if not lock.read(1):
            lock.write(b'0')
            lock.flush()
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            raise SystemExit('Một lượt điều phối khác đang chạy')
        try:
            if args.refresh_only:
                refresh()
                state('refreshed')
                return 0
            return work()
        except Exception as error:
            state('paused', str(error))
            raise
        finally:
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)


if __name__ == '__main__':
    raise SystemExit(main())

