"""Collect only enough VISION JPEGs to reach the prespecified V3 eligibility gate."""
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import msvcrt
from threading import Event
from time import sleep
from zoneinfo import ZoneInfo

from audit_fp import (ROOT, OUT, DISTANCE, archived_rows, audit, candidate_rows,
                              executable_path, group_families, load, scan_records, serial,
                              write_json)
from scripts.collect_vision import LEDGER, PLAN, SOCIAL_LEDGER, collect_one, retry_after_seconds

RECEIPT = OUT/'collection.json'
LOCK = LEDGER.parent/'collection.lock'
MAX_CANDIDATES = 72
TARGET = 20


def pending_candidates(records, known_rows, excluded, counts):
    by_device = defaultdict(set)
    for row in known_rows:
        key = row['image_id']
        if '_I_nat_' in key and key.rsplit('_',1)[-1].isdigit():
            by_device[row['device_id']].add(serial(row))
    pace = defaultdict(list)
    for record in records.values():
        if record.get('status')=='downloaded' and record.get('seconds'):
            pace[record['device_id']].append(record['seconds'])
    from statistics import median
    estimated={device:median(values) for device,values in pace.items()}
    options = {}
    for row in load(PLAN)['rows']:
        key = row['image_id']
        if key in records and records[key]['status']=='downloaded' or key in excluded:
            continue
        existing = ROOT/row['relative_path']
        if existing.exists():
            continue
        options[key] = row

    def choose():
        chosen = []
        while options:
            ranked = []
            for key,row in options.items():
                device = row['device_id']
                gap = min((abs(serial(row)-value) for value in by_device[device]),default=100)
                if gap <= 2:
                    continue
                ranked.append(((counts[device],estimated.get(device,110),-gap,device,key),row))
            if not ranked:
                break
            _,row = min(ranked,key=lambda item:item[0])
            options.pop(row['image_id'])
            by_device[row['device_id']].add(serial(row))
            counts[row['device_id']] += 1
            chosen.append(row)
        return chosen
    return choose()


def warm_scan(audit_data):
    historical=archived_rows()
    by_hash={}
    for row in historical:
        digest=row.get('current_sha256') or row['sha256']
        by_hash.setdefault(digest,dict(row,image_id=digest,sha256=digest))
    exe=executable_path()
    historical_image,errors=scan_records(list(by_hash.values()),exe)
    if errors or len(historical_image)!=len(by_hash):
        raise RuntimeError(f'Cannot verify archive phashes: {errors}')
    all_eligible=[r for rows in audit_data['eligible'].values() for r in rows]
    valid_ids={r['image_id'] for r in all_eligible} | {r['image_id'] for r in audit_data['rejected']
                 if r['reason'] in ('archive_native_serial_gap','archive_serial_and_phash','archive_perceptual_hash','family_member_linked_to_archive')}
    old_nonexact=[r for r in candidate_rows() if r['image_id'] in valid_ids]
    known,errors=scan_records(old_nonexact,exe,verify_format=True)
    if errors or len(known)!=len(old_nonexact):
        raise RuntimeError(f'Cannot verify starting candidates: {errors}')
    blocked={r['image_id'] for r in audit_data['rejected'] if r['image_id'] in known}
    return historical, known, old_nonexact, blocked, {k:r['phash'] for k,r in historical_image.items()}, exe, set(by_hash)


def count_families(rows,known,blocked):
    scoped, _=group_families(rows,{key:r['phash'] for key,r in known.items()},
                            {key:r['capture'] for key,r in known.items()})
    banned={scoped[key] for key in blocked}
    return len(set(scoped.values())-banned)


def run():
    baseline=load(OUT/'eligibility_audit.json')
    records=load(LEDGER)
    start_count=baseline['eligible_families']
    older=load(RECEIPT,{})
    attempts=list(older.get('attempts',[]))
    all_ids={r['image_id'] for r in archived_rows()}
    archive=archived_rows()
    known=candidate_rows()
    choices=pending_candidates(records,archive+known,all_ids | {x['image_id'] for x in attempts},
                               Counter(r['device_id'] for rows in baseline['eligible'].values() for r in rows))
    status='running'
    count=start_count
    only_rate=0
    def persist():
        write_json(RECEIPT,dict(status=status,eligible_families=count,starting_audit_families=start_count,
                   max_connections=2,attempt_limit=MAX_CANDIDATES,attempts=attempts,
                   updated_at=datetime.now(ZoneInfo('Asia/Ho_Chi_Minh')).isoformat()))
    persist()
    try:
        with ThreadPoolExecutor(max_workers=2) as network, ThreadPoolExecutor(max_workers=1) as local:
            old_scan=local.submit(warm_scan,baseline)
            updated=None
            while count<TARGET and choices and len(attempts)<MAX_CANDIDATES:
                pause=retry_after_seconds(dict(load(SOCIAL_LEDGER),**records))
                if pause>0:
                    print(f'VISION Retry-After {pause:.0f}s',flush=True)
                    sleep(pause+1)
                size=min(2,TARGET-count,MAX_CANDIDATES-len(attempts))
                wave,choices=choices[:size],choices[size:]
                flag=Event()
                futures=[network.submit(collect_one,row,records.get(row['image_id']),flag) for row in wave]
                received=[]
                for future in futures:
                    result=future.result()
                    key=result['image_id']
                    records[key]=result
                    attempts.append(result)
                    if result['status']=='downloaded':
                        received.append(result)
                    write_json(LEDGER,records)
                    persist()
                    print(result['status'],key,result.get('seconds',''),result.get('http_status',''),result.get('error',''),flush=True)
                if not received:
                    only_rate += int(flag.is_set())
                    if only_rate>=4:
                        status='rate_limited'
                        break
                    continue
                only_rate=0
                if updated is None:
                    updated=old_scan.result()
                historical, cached, rows, blocked, archived_bits, exe, archive_sha = updated
                extra, errors=scan_records(received,exe,verify_format=True)
                for row in received:
                    key=row['image_id']
                    if key not in extra:
                        continue
                    p=extra[key]['phash']
                    if (row['sha256'] in archive_sha or any((p^q).bit_count()<=DISTANCE for q in archived_bits.values())
                            or any('_I_nat_' in old['image_id'] and old.get('device_id')==row['device_id']
                                   and old['image_id'].rsplit('_',1)[-1].isdigit()
                                   and abs(serial(old)-serial(row))<=2 for old in historical)):
                        blocked.add(key)
                    cached[key]=extra[key]
                    rows.append(row)
                count=count_families(rows,cached,blocked)
                persist()
                print(f'QC {count}/{TARGET} eligible families',flush=True)
        audit()
        count=load(OUT/'eligibility_audit.json')['eligible_families']
        status='complete' if count>=TARGET else (status if status!='running' else 'insufficient')
    except BaseException:
        status='failed'
        raise
    finally:
        persist()
    return 0 if status=='complete' else 2


if __name__=='__main__':
    with LOCK.open('r+b') as gate:
        gate.seek(0)
        msvcrt.locking(gate.fileno(),msvcrt.LK_NBLCK,1)
        try:
            raise SystemExit(run())
        finally:
            gate.seek(0)
            msvcrt.locking(gate.fileno(),msvcrt.LK_UNLCK,1)


