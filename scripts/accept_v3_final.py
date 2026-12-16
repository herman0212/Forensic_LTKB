"""Verify candidates against frozen evidence and evaluate V3 only after an eligible seal."""

import msvcrt
from collections import Counter
from datetime import datetime, timezone
from itertools import product

from core.dataset_variants import DIFFICULTIES, SCENARIOS, build_variant
from core.exiftool import ExifToolError, executable_path, extract_metadata_batch, field, validate_readable_jpeg
from core.isolation_forest import MODEL_ROOT, load_model
from core.quality_near_duplicate import image_phash
from core.sha256 import sha256_file
from core.stage_b_quality import survey_social
from core.tool_artifacts import classify_deltas, control_report
from scripts.collect_vision import ROOT, SOCIAL_LEDGER, load
from scripts.experiment_data import FROZEN, read_evidence, verify_after
from scripts.prioritize_vision_test import OUT
from scripts.survey_metadata import write_json
from scripts.v2_dataset import MANIFEST as V2, round_robin
from scripts.v3_dataset import (DISTANCE, MANIFEST as V3, candidate_rows, group_families, serial, time_value,
                                verified_nature)
from scripts.v3_evaluate import evaluate, group_intervals
from scripts.v3_experiment import enrich

FINAL = OUT / 'final_test/manifest.json'
CONTROLS = OUT / 'final_test/rewrite_controls.json'
SEAL = OUT / 'final_test/freeze_receipt.json'
RESULTS = OUT / 'final_test/results.json'
DATA = ROOT / 'dataset/v3_acceptance'


def preserved():
    snapshot = load(OUT / 'freeze_existing.json')['files']
    errors = [name for name, digest in snapshot.items() if not (ROOT/name).is_file() or sha256_file(ROOT/name) != digest]
    if errors:
        raise ValueError(f'Niêm phong V1–V3 không khớp: {errors}')
    return len(snapshot)


def history():
    return load(FROZEN) + load(V2) + load(V3)


def compare(candidate, old, known_digests):
    identity = candidate['image_id']
    if candidate['sha256'] in known_digests or identity in old:
        return 'historical_parent_or_sha256'
    if any(row['device_id'] == candidate['device_id'] and abs(serial(row)-serial(candidate)) <= 2 for row in old.values()):
        return 'historical_native_serial_gap_at_most_2'
    return None


def scan_records(rows, exe, verify_format=False):
    result, rejects = {}, []
    for offset in range(0, len(rows), 16):
        batch = {}
        for row in rows[offset:offset+16]:
            path = (ROOT / row['relative_path']).resolve()
            expected = row.get('sha256') or row['current_sha256']
            try:
                if not path.is_relative_to(ROOT / 'dataset') or sha256_file(path) != expected:
                    raise ValueError('SHA-256 khác biên nhận hoặc đường dẫn ngoài dataset')
                if verify_format:
                    validate_readable_jpeg(path)
                batch[path] = row
            except (ValueError, OSError, SyntaxError) as error:
                rejects.append(dict(image_id=row['image_id'], reason=str(error)))
        parts = extract_metadata_batch(list(batch), exe, 120) if batch else {}
        for path, row in batch.items():
            try:
                raw = parts[path]
                phash = image_phash(path, field(raw, 'Orientation'))
                expected = row.get('sha256') or row['current_sha256']
                if any(key.endswith(':Error') for key in raw) or sha256_file(path) != expected:
                    raise ValueError('ExifTool hoặc SHA-256 không hợp lệ')
                result[row['image_id']] = dict(metadata=raw, phash=phash, capture=time_value(raw, 'DateTimeOriginal'))
            except (KeyError, ValueError, OSError, SyntaxError) as error:
                rejects.append(dict(image_id=row['image_id'], reason=str(error)))
    return result, rejects


def inventory_and_candidates(exe, historical):
    current = candidate_rows()
    # Inventory is independent of the frozen Train/Validation manifest.
    accepted = []
    rejected = []
    seen = set()
    for row in current:
        path = (ROOT / row['relative_path']).resolve()
        try:
            if not path.is_relative_to(ROOT/'dataset') or not row['url'].startswith('https://lesc.dinfo.unifi.it/VISION/dataset/'):
                raise ValueError('Provenance ngoài VISION')
            if sha256_file(path) != row['sha256'] or row['sha256'] in seen:
                raise ValueError('SHA-256 khác biên nhận hoặc trùng ảnh')
            accepted.append(row)
            seen.add(row['sha256'])
        except (ValueError, OSError) as error:
            rejected.append(dict(image_id=row['image_id'], reason=str(error)))
    write_json(OUT/'vision_inventory.json', dict(ledger_total=len(current), verified=len(accepted), rejects=rejected,
               devices=dict(Counter(r['device_id'] for r in accepted)), rows=accepted))
    published_original = {row['image_id']: row for row in historical if row['label'] == 'original'}
    all_digests = {row['current_sha256'] for row in historical}
    development = [r for r in load(V3) if r['split'] != 'test']
    devices = {r['device_id'] for r in development}
    model_keys = {tuple(r['model_key']) for r in development if r['label'] == 'original'}
    candidates = []
    for row in accepted:
        if row['split'] != 'test':
            continue
        reason = compare(row, published_original, all_digests)
        if row['device_id'] in devices:
            reason = 'development_device'
        if reason:
            rejected.append(dict(image_id=row['image_id'], reason=reason))
        else:
            candidates.append(row)
    inspected, issues = scan_records(candidates, exe, verify_format=True)
    hist_records, hist_issues = scan_records(list(published_original.values()), exe)
    if hist_issues:
        raise ValueError(f'Đối chiếu dữ liệu lịch sử không đầy đủ: {hist_issues}')
    rejected.extend(issues)
    eligible = []
    for row in candidates:
        identity = row['image_id']
        if identity not in inspected:
            continue
        item = inspected[identity]
        raw = item['metadata']
        make, model = field(raw, 'Make'), field(raw, 'Model')
        key = [str(make).strip().casefold(), str(model).strip().casefold()]
        near = sorted((int((item['phash'] ^ ref['phash']).bit_count()), old_id)
                      for old_id, ref in hist_records.items() if (item['phash'] ^ ref['phash']).bit_count() <= DISTANCE)
        if near or not make or not model or tuple(key) in model_keys:
            rejected.append(dict(image_id=identity, reason='near_historical_or_development_model', nearby=near))
            continue
        eligible.append(dict(image_id=identity, parent_id=None, relative_path=row['relative_path'], source='VISION',
                     source_url=row['url'], device_id=row['device_id'], device_make=make, device_model=model,
                     model_key=key, split='test', label='original', scenario=None, difficulty=None,
                     nature='insufficient_information', license='https://creativecommons.org/licenses/by-sa/4.0/',
                     original_sha256=row['sha256'], current_sha256=row['sha256']))
    hashes = {key: val['phash'] for key, val in inspected.items()}
    families, edges = group_families(eligible, hashes, {key: val['capture'] for key, val in inspected.items()})
    one_per_group = []
    seen_groups = set()
    for parent in round_robin(eligible):
        family = families[parent['image_id']]
        if family not in seen_groups:
            one_per_group.append(dict(parent, family_id=family))
            seen_groups.add(family)
    audit = dict(stage='candidates_only', compared_historical_originals=len(hist_records), candidates=len(candidates),
                 inspected=len(inspected), verified_families=len(one_per_group),
                 devices=len({r['device_id'] for r in one_per_group}), eligible=one_per_group,
                 reasons=dict(Counter(row['reason'] for row in rejected)), excluded=rejected, edges=edges)
    write_json(OUT/'final_test/candidate_qc.json', audit)
    return one_per_group, inspected, hist_records, audit


def create_final(exe, historical, candidates, inspected, old_phashes, protocol, audit):
    required = set(product(SCENARIOS, DIFFICULTIES))
    if audit['verified_families'] < protocol['min_families'] or audit['devices'] < protocol['min_physical_devices']:
        return None
    limit = min(len(candidates), protocol['preferred_families'], protocol['max_families'])
    parents = candidates[:limit]
    # Full historical derivative pHash audit is deferred until enough independent native families exist.
    archived = {row['current_sha256']: row for row in historical if row['label'] != 'original'}
    old_variants, issues = scan_records([dict(row, image_id=digest) for digest, row in archived.items()], exe)
    if issues:
        raise ValueError(f'Không hoàn thành đối chiếu pHash dẫn xuất lịch sử: {issues}')
    historical_phashes = {**old_phashes, **old_variants}
    overlaps = {p['image_id'] for p in parents if any(
        (inspected[p['image_id']]['phash'] ^ old['phash']).bit_count() <= DISTANCE for old in historical_phashes.values())}
    parents = [row for row in parents if row['image_id'] not in overlaps]
    if len(parents) < protocol['min_families']:
        write_json(OUT/'final_test/preparation_qc.json', dict(reason='historical_derivative_phash', held=sorted(overlaps)))
        return None
    devices = {row['device_id'] for row in parents}
    if len(devices) < protocol['min_physical_devices']:
        return None
    old_sha = {row['current_sha256'] for row in historical}
    seen = old_sha | {row['current_sha256'] for row in parents}
    by_parent = {row['image_id']: row for row in parents}
    hashes = {row['image_id']: inspected[row['image_id']]['phash'] for row in parents}
    derived, controls, failures, deltas = [], [], [], {}
    keys = set()
    schedule = [(scenario, difficulty) for difficulty in DIFFICULTIES for scenario in SCENARIOS]
    socials, social_qc = survey_social(parents, load(SOCIAL_LEDGER, {}))
    control_progress = OUT/'final_test/control_progress.json'
    previous = load(control_progress, {})

    def add(parent, kind, difficulty=None, pair=None):
        key = parent['image_id']
        try:
            raw = inspected[key]['metadata']
            row, _ = build_variant(parent, raw, exe, kind, difficulty, pair, DATA/'derived')
            digest = row['current_sha256']
            if digest in seen:
                raise ValueError('SHA-256 trùng ảnh lịch sử hoặc Final Test')
            path = (ROOT/row['relative_path']).resolve()
            after = extract_metadata_batch([path], exe)[path]
            phash = image_phash(path, field(after, 'Orientation'))
            if any((phash ^ old['phash']).bit_count() <= DISTANCE for old in historical_phashes.values()):
                raise ValueError('Dẫn xuất gần trùng pHash ảnh lịch sử')
            if any((phash ^ other).bit_count() <= DISTANCE for image, other in hashes.items()
                   if (by_parent.get(image) or next(item for item in derived if item['image_id'] == image))['family_id']
                   != parent['family_id']):
                raise ValueError('Dẫn xuất gần trùng một họ Final Test khác')
            hashes[row['image_id']] = phash
            deltas[row['image_id']] = classify_deltas(raw, after, row['transformation_history'][0]['requested'])
            nature, basis = verified_nature(row, raw, after)
            derived.append(dict(row, family_id=parent['family_id'], nature=nature, nature_basis=basis))
            seen.add(digest)
            return True
        except (ValueError, KeyError, OSError, ExifToolError) as error:
            failures.append(dict(parent_id=key, action=kind, difficulty=difficulty, reason=str(error)))
            return False

    for i, parent in enumerate(parents):
        pending = [condition for condition in schedule if condition not in keys]
        condition = pending[0] if pending else schedule[i % len(schedule)]
        scenario, level = condition
        if add(parent, scenario, level):
            keys.add(condition)
        else:
            for alternative in pending[1:]:
                if add(parent, *alternative):
                    keys.add(alternative)
                    break
        pair = socials.get(parent['image_id'])
        if not pair or not add(parent, 'social', pair=pair):
            add(parent, ('resize', 'editor_export')[i % 2])
        if len(controls) < protocol['rewrite_min'] and parent['device_id'] not in {r['device_id'] for r in controls}:
            try:
                key = f"{parent['image_id']}__rewrite_control"
                control = control_report(parent, exe, ROOT, previous.get(key), DATA/'rewrite_control')
                if control['status'] == 'verified_rewrite' and control['sha256'] not in seen:
                    previous[key] = control
                    write_json(control_progress, previous)
                    control = dict(control, device_id=parent['device_id'], label='rewrite_control',
                                   family_id=parent['family_id'], current_sha256=control['sha256'])
                    seen.add(control['sha256'])
                    controls.append(control)
            except (ValueError, OSError, ExifToolError) as error:
                failures.append(dict(parent_id=parent['image_id'], action='rewrite_control', reason=str(error)))
    rows = parents + derived
    observed = Counter(row['label'] for row in rows)
    nature = Counter(row['nature'] for row in derived if row['label'] == 'manipulated')
    readiness = dict(conditions=[list(item) for item in sorted(keys)], missing=[list(item) for item in sorted(required-keys)],
                     observed=observed, nature=nature, failures=failures, control_count=len(controls),
                     held_near_historical=sorted(overlaps), compared_historical=len(historical_phashes), social=social_qc)
    write_json(OUT/'final_test/preparation_qc.json', readiness)
    write_json(OUT/'final_test/tool_artifacts.json', dict(deltas=deltas, controls=controls))
    if (keys != required or observed['benign_processed'] < protocol['benign_min'] or len(controls) < protocol['rewrite_min']
            or not nature['explicit_inconsistency'] or not nature['plausible_change']):
        return None
    write_json(CONTROLS, controls)
    write_json(FINAL, rows)
    write_json(SEAL, dict(sealed=datetime.now(timezone.utc).isoformat(), manifest_sha256=sha256_file(FINAL),
                     controls_sha256=sha256_file(CONTROLS), protocol_sha256=sha256_file(OUT/'final_test_protocol.json'),
                     families=len(parents), devices=len(devices), no_exposure_to_predictions=True))
    return rows


def score_final(rows, exe):
    seal = load(SEAL)
    if (sha256_file(FINAL) != seal['manifest_sha256'] or sha256_file(CONTROLS) != seal['controls_sha256']
            or sha256_file(OUT/'final_test_protocol.json') != seal['protocol_sha256']):
        raise ValueError('Biên nhận Final Test không khớp')
    preserved()
    controls = load(CONTROLS)
    data, prepared, times, errors = read_evidence(rows + controls, exe)
    if errors:
        raise ValueError(errors)
    enrich(data)
    versions = {'V1': load_model(MODEL_ROOT / load(MODEL_ROOT/'active.json')['path']),
                'V2': load_model(MODEL_ROOT/'v2/IF-V2.joblib'),
                'V3': load_model(MODEL_ROOT/'v3/IF-V3.joblib')}
    scores, outcomes = {}, {}
    for name, model in versions.items():
        scores[name], outcomes[name] = evaluate(model, rows, data, controls)
    intervals = group_intervals(rows, scores['V2'], scores['V3'],
                               (versions['V2']['threshold'], versions['V3']['threshold']), repeats=1000)
    integrity = verify_after(rows + controls, prepared, times, errors, OUT/'final_test/integrity.json')
    if integrity['equal'] != integrity['images']:
        raise ValueError('SHA-256 trước–sau không khớp')
    write_json(OUT/'final_test/scores.json', [dict(image_id=row['image_id'], family_id=row['family_id'],
               values={name: float(score[i]) for name, score in scores.items()}) for i, row in enumerate(rows)])
    write_json(RESULTS, dict(models=outcomes, manifest=seal, integrity=integrity, paired_v3_minus_v2=intervals,
                            evaluated=datetime.now(timezone.utc).isoformat(), preserved_files=preserved()))


def assess():
    count = preserved()
    print(f'{count} tệp đã niêm phong khớp SHA-256.')
    if RESULTS.exists():
        print('Final Test đã chấm và lưu; không lặp lại.')
        return
    exe = executable_path()
    if SEAL.exists():
        rows = load(FINAL)
    else:
        historical = history()
        protocol = load(OUT / 'final_test_protocol.json')
        candidates, inspected, references, audit = inventory_and_candidates(exe, historical)
        rows = create_final(exe, historical, candidates, inspected, references, protocol, audit)
        print(f"{audit['verified_families']} họ hợp lệ sơ bộ trên {audit['devices']} thiết bị.")
    if rows:
        score_final(rows, exe)
        print('Final Test V3 được chấm sau khi niêm phong.')
        from scripts.report_v3_acceptance import main as report
        report()
    else:
        print('Final Test chưa đạt điều kiện; không chấm điểm.')


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    with (OUT/'acceptance.lock').open('a+b') as lock:
        lock.seek(0)
        if not lock.read(1):
            lock.write(b'0')
            lock.flush()
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            print('Một lượt kiểm toán Final Test đang hoạt động.')
            return
        try:
            assess()
        finally:
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)


def after_vision_batch():
    if RESULTS.exists() or not (OUT/'final_test_protocol.json').exists():
        return
    protocol = load(OUT/'final_test_protocol.json')
    historical = history()
    old = {row['image_id']: row for row in historical if row['label'] == 'original'}
    digests = {row['current_sha256'] for row in historical}
    fresh = [row for row in candidate_rows() if row['split'] == 'test' and not compare(row, old, digests)]
    if len(fresh) >= protocol['min_families'] and len({r['device_id'] for r in fresh}) >= protocol['min_physical_devices']:
        main()


if __name__ == '__main__':
    main()
