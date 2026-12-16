"""Read-only independence audit for the supplemental V3 controlled experiment."""
import hashlib
import re
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
import sys
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from core.exiftool import executable_path, field, version
from core.sha256 import sha256_file
from scripts.accept_v3_final import FINAL, history, scan_records as original_scan, time_value
from scripts.collect_vision import load
from scripts.survey_metadata import write_json
from scripts.v3_dataset import DISTANCE, candidate_rows, group_families, serial

CONTROL_PATHS = (
    'outputs/final_evidence/dataset/rewrite_controls.json',
    'outputs/v2/rewrite_controls.json',
    'outputs/v3/dataset/rewrite_controls.json',
    'outputs/v3_acceptance/final_test/rewrite_controls.json',
)


def archived_rows():
    rows = history() + load(FINAL)
    for path in CONTROL_PATHS:
        rows.extend(r for r in load(ROOT/path)
                    if r.get('status') == 'verified_rewrite' and r.get('relative_path'))
    controlled = load(ROOT/'outputs/v3_controlled_experiment/manifest.json')
    for row in controlled['rows']:
        native_id=row['parent_id'] or row['image_id']
        rows.append(dict(row,image_id=native_id,parent_id=None,relative_path=row['source_relative_path'],
                         current_sha256=row['source_sha256'],sha256=row['source_sha256']))
    previous = load(ROOT/'outputs/v3_1/independent_manifest.json')
    rows.extend(previous)
    controlled = load(ROOT/'outputs/v3_controlled_experiment/manifest.json')
    rows.extend(r for r in controlled['rows'] if r['label'])
    return rows


def protected_hashes():
    root = ROOT/'outputs/v3_acceptance'
    sealed = load(root/'freeze_existing.json')['files']
    source = load(root/'completion_source_sha256.json')
    acceptance = ROOT/'outputs/FINAL_ACCEPTANCE_REPORT.md'
    assert len(sealed) == 145 and len(source) == 56
    stable = {**sealed, **source}
    checked = {
        str(p.relative_to(ROOT)): sha256_file(p)
        for p in [acceptance, ROOT/'outputs/HANDOVER_REPORT.md',
                  root/'final_test/manifest.json', root/'final_test/rewrite_controls.json',
                  root/'final_test/results.json', root/'final_test/scores.json',
                  root/'final_test/freeze_receipt.json', root/'final_test_protocol.json']
    }
    errors = [name for name, digest in stable.items() if sha256_file(ROOT/name) != digest]
    if errors:
        raise ValueError(f'Historical sealed hash mismatch: {errors}')
    return checked


def historical_variant(path):
    return any(path.is_relative_to(ROOT/dir) for dir in
               ('outputs/v3_1/independent_variants','outputs/v3_controlled_experiment/interventions'))


def scan_records(rows, exe, verify_format=False):
    from core.exiftool import extract_metadata_batch,validate_readable_jpeg
    from core.quality_near_duplicate import image_phash
    native=[]
    derived=[]
    for row in rows:
        path=(ROOT/row['relative_path']).resolve()
        (derived if historical_variant(path) else native).append(row)
    records,errors=original_scan(native,exe,verify_format)
    for offset in range(0,len(derived),16):
        batch=derived[offset:offset+16]
        paths=[(ROOT/r['relative_path']).resolve() for r in batch]
        metadata=extract_metadata_batch(paths,exe,120)
        for path,row in zip(paths,batch):
            digest=row.get('sha256') or row['current_sha256']
            observed=metadata[path]
            if not observed or any(k.endswith(':Error') for k in observed) or sha256_file(path)!=digest:
                raise ValueError(f'Historical derived JPEG cannot be verified: {path}')
            validate_readable_jpeg(path)
            bits=image_phash(path,field(observed,'Orientation'))
            if sha256_file(path)!=digest:
                raise ValueError(path)
            records[row['image_id']]={'phash':bits,'capture':time_value(observed,'DateTimeOriginal'),'metadata':observed}
    return records,errors


def archived_phashes(rows, exe):
    identities = {}
    by_content = {}
    for row in rows:
        path = (ROOT/row['relative_path']).resolve()
        expected = row.get('current_sha256') or row.get('sha256')
        if not (path.is_relative_to(ROOT/'dataset') or historical_variant(path)) or sha256_file(path) != expected:
            raise ValueError(f'Archive image hash mismatch: {path}')
        identities[row['image_id']] = row
        by_content.setdefault(expected, dict(row, image_id=expected, sha256=expected))
    records, failures = scan_records(list(by_content.values()), exe)
    if failures or len(records) != len(by_content):
        raise ValueError(f'Incomplete historical pHash comparison: {failures}')
    return identities, {key: bits['phash'] for key, bits in records.items()}


def audit():
    before = protected_hashes()
    archive = archived_rows()
    exe = executable_path()
    historical_ids, history_hashes = archived_phashes(archive, exe)
    historic_parents = {r.get('parent_id') for r in archive} - {None}
    earlier_source_hashes = {r.get('original_sha256') or r.get('source_sha256') for r in archive} - {None}
    native_history = defaultdict(list)
    for row in archive:
        if re.fullmatch(r'D\d{2}_I_nat_\d+', row['image_id']):
            native_history[row['device_id']].append(row)

    paths, rejected, complete = {}, [], []
    pool = candidate_rows()
    for row in pool:
        key = row['image_id']
        path = (ROOT/row['relative_path']).resolve()
        allowed = (ROOT/'dataset/pilot', ROOT/'dataset/source/vision')
        if (not any(path.is_relative_to(folder) for folder in allowed)
                or not re.fullmatch(r'D\d{2}_I_nat_\d+', key)
                or not row['url'].startswith('https://lesc.dinfo.unifi.it/VISION/dataset/')
                or row['url'].rsplit('/',1)[-1] != path.name
                or path.stem != key):
            rejected.append({'image_id':key,'reason':'invalid_vision_provenance'})
            continue
        if key in paths:
            raise ValueError(f'Duplicate candidate identity: {key}')
        digest = sha256_file(path)
        if path.is_relative_to(allowed[1]):
            receipt = path.with_suffix('.receipt.json')
            if not receipt.is_file():
                rejected.append({'image_id':key,'reason':'missing_download_receipt'})
                continue
            receipt_data = load(receipt)
            if receipt_data['url'] != row['url'] or receipt_data['sha256'] != digest:
                rejected.append({'image_id':key,'reason':'download_receipt_mismatch'})
                continue
        paths[key] = digest
        if digest != row['sha256']:
            rejected.append({'image_id':key,'reason':'sha256_does_not_match_ledger'})
            continue
        if key in historical_ids or key in historic_parents or digest in history_hashes or digest in earlier_source_hashes:
            rejected.append({'image_id':key,'reason':'archive_identity_parent_or_sha256'})
            continue
        complete.append(row)

    scanned, scan_rejects = scan_records(complete, exe, verify_format=True)
    rejected.extend({'image_id':r['image_id'],'reason':'jpeg_metadata_or_integrity','detail':r['reason']} for r in scan_rejects)
    remaining = [r for r in complete if r['image_id'] in scanned]
    groups, edges = group_families(remaining, {k:r['phash'] for k,r in scanned.items()},
                                   {k:r['capture'] for k,r in scanned.items()})
    blocked_family = set()
    directly_blocked = set()
    for row in remaining:
        key = row['image_id']
        native_hits = sorted({old['image_id'] for old in native_history[row['device_id']]
                              if abs(serial(old)-serial(row)) <= 2})
        nearby = sorted((int((scanned[key]['phash'] ^ phash).bit_count()), digest)
                        for digest, phash in history_hashes.items()
                        if (scanned[key]['phash'] ^ phash).bit_count() <= DISTANCE)
        if native_hits or nearby:
            blocked_family.add(groups[key])
            directly_blocked.add(key)
            reason = ('archive_serial_and_phash' if native_hits and nearby
                      else 'archive_native_serial_gap' if native_hits else 'archive_perceptual_hash')
            rejected.append({'image_id':key,'reason':reason,'archive_serial_hits':native_hits,
                             'archive_phash_hits':nearby})

    families = defaultdict(list)
    for row in remaining:
        key = row['image_id']
        family = groups[key]
        if family in blocked_family:
            if key not in directly_blocked:
                rejected.append({'image_id':key,'reason':'family_member_linked_to_archive','family_id':family})
            continue
        families[family].append({
            'image_id':key, 'parent_id':None, 'family_id':family, 'device_id':row['device_id'],
            'device_make':field(scanned[key]['metadata'], 'Make'),
            'device_model':field(scanned[key]['metadata'], 'Model'),
            'source':'VISION', 'source_url':row['url'], 'relative_path':row['relative_path'],
            'sha256':row['sha256'], 'phash':f"{scanned[key]['phash']:016x}",
        })
    pool_by_id = {r['image_id']:r for r in pool}
    after = {key:sha256_file(ROOT/pool_by_id[key]['relative_path']) for key in paths}
    assert after == paths
    assert protected_hashes() == before
    integrity = {
        'status':'PASS', 'scope':'JPEG discovery and eligibility audit, with no inference',
        'checks':[{'image_id':key,'sha256_before':digest,'sha256_after':after[key],
                   'matches_published_receipt':digest == pool_by_id[key]['sha256']}
                  for key,digest in sorted(paths.items())],
        'sealed_files_verified':145,'v3_source_files_verified':56,'protected_original_files':before,
    }
    assert len({r['image_id'] for r in rejected}) == len(rejected)
    assert len(rejected) + sum(map(len,families.values())) == len(pool)
    qa = {
        'recorded':datetime.now(ZoneInfo('Asia/Ho_Chi_Minh')).isoformat(),
        'protocol_sha256':sha256_file(OUT/'protocol.json'),
        'exiftool':version(exe), 'candidate_jpegs':len(pool), 'jpeg_sha256_verified':len(paths),
        'archive_records':len(archive), 'archive_distinct_sha256':len(history_hashes),
        'post_exact_filter_candidates':len(complete), 'successfully_inspected':len(scanned),
        'eligible_rows':sum(map(len,families.values())), 'eligible_families':len(families),
        'eligible_devices':len({r['device_id'] for rs in families.values() for r in rs}),
        'family_shortfall':max(0,20-len(families)),
        'reasons':dict(sorted(Counter(r['reason'] for r in rejected).items())),
        'rejected':rejected, 'family_edges':edges, 'eligible':dict(sorted(families.items())),
        'release_hashes_validated_before_after':True,
    }
    write_json(OUT/'sha256.json', integrity)
    write_json(OUT/'eligibility_audit.json', qa)
    print({k:v for k,v in qa.items() if k not in ('eligible','rejected','family_edges')})


if __name__ == '__main__':
    audit()


