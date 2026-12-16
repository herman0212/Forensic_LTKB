"""Freeze the V2 choice on Validation, then score untouched Final Test."""

import json
from collections import Counter
from datetime import datetime, timezone
from itertools import product
from time import perf_counter

import numpy as np
from sklearn.metrics import average_precision_score, f1_score, precision_score, recall_score, roc_auc_score

from core.exiftool import executable_path, numeric, version
from core.isolation_forest import (DEFINITIONS, MODEL_ROOT, V2_CONFIGS, calculate_anomaly_score,
                                   load_model, preprocess_features, save_model, train_model)
from core.sha256 import sha256_file
from scripts.collect_vision import load
from scripts.experiment import metrics, statistics_by, truth
from scripts.experiment_data import EVIDENCE, FROZEN, read_evidence, verify_after
from scripts.survey_metadata import write_json
from scripts.v2_dataset import BASE, MANIFEST, SPLITS, assemble, v1_receipt

MODEL = 'IF-V2'
FPR_LIMIT = .20
REWRITE_LIMIT = .25
MIN_COVERAGE = .30
GRID = tuple(product((100, 200), ('auto', .75), (.75, 1.0)))


def constrained_threshold(labels, scores, rewrite_scores, fpr_limit=FPR_LIMIT, rewrite_limit=REWRITE_LIMIT):
    scores, rewrite_scores = np.asarray(scores), np.asarray(rewrite_scores)
    negative, positive = scores[labels == 0], scores[labels == 1]
    if min(len(negative), len(positive), len(rewrite_scores)) == 0:
        raise ValueError('Validation cần ảnh dương, ảnh âm và rewrite-control độc lập')
    all_scores = np.concatenate([scores, rewrite_scores])
    options = np.unique(np.append(all_scores, np.nextafter(all_scores.max(), np.inf)))
    best = None
    for cut in options:
        fpr = float(np.mean(negative >= cut))
        rewrite = float(np.mean(rewrite_scores >= cut))
        if fpr > fpr_limit or rewrite > rewrite_limit:
            continue
        recall = float(np.mean(positive >= cut))
        key = (recall, -fpr, -rewrite, float(cut))
        if best is None or key > best[0]:
            best = (key, float(cut), rewrite)
    _, threshold, rewrite = best
    return threshold, metrics(labels, scores, threshold), rewrite


def prune_features(train, parent_features, controls):
    changes = {}
    profile = {}
    names = dict.fromkeys(name for fields in V2_CONFIGS.values() for name in fields)
    for name in names:
        values = [numeric(row.get(name)) for row in train]
        observed = [v for v in values if v is not None]
        drift = [cid for cid, repair, parent in controls
                 if parent_features[parent].get(name) != repair.get(name)]
        coverage = len(observed) / len(values)
        if drift:
            changes[name] = 'thay đổi trong đối chứng tái ghi Validation'
        elif coverage < MIN_COVERAGE:
            changes[name] = 'dưới độ phủ Train tối thiểu 30%'
        elif len(set(observed)) < 2:
            changes[name] = 'giá trị quan sát không biến thiên trên Train'
        profile[name] = dict(coverage=coverage, distinct=len(set(observed)), changed_controls=drift,
                             definition=DEFINITIONS[name], excluded=changes.get(name))
    return changes, profile


def audit_score(bundle, rows, labels):
    model = bundle['estimator']
    matrix = preprocess_features(rows, bundle['preprocessor'])
    score = calculate_anomaly_score(bundle, rows)
    raw = model.score_samples(matrix)
    decision = model.decision_function(matrix)
    custom = score >= bundle['threshold']
    result = metrics(labels, score, bundle['threshold'])
    checks = dict(score_equals_negative_sample_score=bool(np.array_equal(score, -raw)),
                  decision_equals_sample_score_minus_offset=bool(np.allclose(decision, raw - model.offset_)),
                  native_predict_matches_decision=bool(np.array_equal(model.predict(matrix) == -1, decision < 0)),
                  roc_auc_matches_sklearn=bool(np.isclose(result['roc_auc'], roc_auc_score(labels, score))),
                  ap_matches_sklearn=bool(np.isclose(result['average_precision'], average_precision_score(labels, score))),
                  f1_matches_sklearn=bool(np.isclose(result['f1'], f1_score(labels, custom, zero_division=0))),
                  recall_matches_sklearn=bool(np.isclose(result['recall'], recall_score(labels, custom, zero_division=0))),
                  precision_matches_sklearn=result['precision'] is None or
                  bool(np.isclose(result['precision'], precision_score(labels, custom, zero_division=0))))
    if not all(checks.values()):
        raise ValueError(f'Kiểm toán điểm không đạt: {checks}')
    return score, result, dict(checks=checks, native_offset=float(model.offset_),
                               custom_threshold=bundle['threshold'],
                               custom_differs_from_native=int(np.count_nonzero(custom != (decision < 0))),
                               inverse_direction_auc=float(roc_auc_score(labels, raw)))


def train_select(train, validation, y, rewritten, dropped, sha):
    trials = []
    for name, features in V2_CONFIGS.items():
        retained = [feature for feature in features if feature not in dropped]
        if not retained:
            continue
        for count, max_samples, max_features in GRID:
            bundle = train_model(train, retained, prune=True, random_state=42, n_estimators=count,
                                 max_samples=max_samples, max_features=max_features)
            scores = calculate_anomaly_score(bundle, validation)
            rewrite_scores = calculate_anomaly_score(bundle, rewritten)
            threshold, outcome, rewrite_fpr = constrained_threshold(y, scores, rewrite_scores)
            config = dict(group=name, threshold=threshold, validation=outcome, rewrite_fpr=rewrite_fpr,
                          parameters=bundle['parameters'], preprocessor=bundle['preprocessor'])
            trials.append((bundle, config))
    if not trials:
        raise ValueError('Không còn cấu hình hợp lệ từ Train và rewrite-control')
    bundle, chosen = max(trials, key=lambda trial: (
        trial[1]['validation']['recall'], -trial[1]['validation']['fpr'], -trial[1]['rewrite_fpr'],
        trial[1]['validation']['roc_auc'], -len(trial[1]['preprocessor']['order'])))
    bundle.update(name=MODEL, threshold=chosen['threshold'], validation=chosen['validation'], manifest_sha256=sha,
                  threshold_method='Tối đa recall Validation với FPR ≤ 20% và rewrite-control ≤ 25%')
    return bundle, chosen, [trial[1] for trial in trials]


def features_for(rows, evidence):
    return [evidence[row['image_id']]['features'] for row in rows]


def paired_bootstrap(rows, labels, first, second, first_threshold, second_threshold):
    parents = list(dict.fromkeys(row.get('parent_id') or row['image_id'] for row in rows))
    groups = {parent: [] for parent in parents}
    for index, row in enumerate(rows):
        groups[row.get('parent_id') or row['image_id']].append(index)
    random = np.random.default_rng(42)
    deltas = {key: [] for key in ('roc_auc', 'recall', 'fpr')}
    for _ in range(1000):
        indices = np.asarray([i for parent in random.choice(parents, len(parents), replace=True) for i in groups[parent]])
        y = labels[indices]
        a = metrics(y, first[indices], first_threshold)
        b = metrics(y, second[indices], second_threshold)
        for name in deltas:
            if a[name] is not None and b[name] is not None:
                deltas[name].append(b[name] - a[name])
    return dict(paired_v2_minus_v1_ci95={name: np.quantile(values, [.025, .975]).tolist()
                                        for name, values in deltas.items() if values},
                resampling_units=len(parents), replicates=1000)


def test_summary(bundle, rows, evidence):
    y = truth(rows)
    score, outcome, audit = audit_score(bundle, features_for(rows, evidence), y)
    cut = bundle['threshold']
    return score, dict(test=outcome, feature_count=len(bundle['preprocessor']['order']), audit=audit,
                       by_scenario=statistics_by(rows, y, score, cut, lambda r: r.get('scenario')),
                       by_difficulty=statistics_by(rows, y, score, cut, lambda r: r.get('difficulty')),
                       by_label=statistics_by(rows, y, score, cut, lambda r: r['label']),
                       by_device=statistics_by(rows, y, score, cut, lambda r: r['device_id']),
                       by_action=statistics_by(rows, y, score, cut, lambda r:
                           r.get('transformation_history', [{}])[0].get('action')
                           if r['label'] != 'original' else None))


def main():
    published = BASE / 'results.json'
    if published.exists():
        print('Đã có kết quả V2 cho snapshot này. Dữ liệu và ngưỡng giữ nguyên.')
        return
    start = perf_counter()
    rows = assemble()
    sha = sha256_file(MANIFEST)
    controls = load(BASE / 'rewrite_controls.json')
    tool = executable_path()
    dev_rows = [row for row in rows + controls if row['split'] != 'test']
    dev, before, timings, errors = read_evidence(dev_rows, tool)
    if errors:
        raise RuntimeError(errors)
    train = [r for r in rows if r['split'] == 'train']
    validation = [r for r in rows if r['split'] == 'validation']
    validation_controls = [r for r in controls if r['split'] == 'validation']
    test = [r for r in rows if r['split'] == 'test']
    test_controls = [r for r in controls if r['split'] == 'test']
    train_features = features_for(train, dev)
    validation_features = features_for(validation, dev)
    rewrite_features = features_for(validation_controls, dev)
    dropped, profile = prune_features(train_features, {key: val['features'] for key, val in dev.items()}, [
        (row['image_id'], values, row['parent_id']) for row, values in zip(validation_controls, rewrite_features)])
    receipt = BASE / 'selection_frozen.json'
    model_path = MODEL_ROOT / 'v2' / (MODEL + '.joblib')
    if receipt.exists():
        selection = load(receipt)
        if selection['manifest_sha256'] != sha:
            raise ValueError('Mô hình đóng băng không cùng manifest')
        bundle = load_model(model_path)
    else:
        bundle, chosen, trials = train_select(train_features, validation_features, truth(validation),
                                              rewrite_features, dropped, sha)
        save_model(model_path, bundle)
        model_sha = sha256_file(model_path)
        write_json(model_path.with_suffix('.json'), dict(sha256=model_sha, choice=chosen, manifest_sha256=sha))
        selection = dict(manifest_sha256=sha, model_sha256=model_sha, choice=chosen, trials=trials,
                         freeze_time=datetime.now(timezone.utc).isoformat(), feature_profile=profile,
                         policy=dict(fpr_limit=FPR_LIMIT, control_fpr_limit=REWRITE_LIMIT, min_coverage=MIN_COVERAGE))
        write_json(receipt, selection)

    final, test_before, test_times, test_errors = read_evidence(test + test_controls, tool)
    if test_errors:
        raise RuntimeError(test_errors)
    v1_pointer = load(MODEL_ROOT / 'active.json')
    v1 = load_model(MODEL_ROOT / v1_pointer['path'])
    y_test = truth(test)
    v1_scores, v1_outcome = test_summary(v1, test, final)
    v2_scores, v2_outcome = test_summary(bundle, test, final)
    for model, outcome in ((v1, v1_outcome), (bundle, v2_outcome)):
        threshold = model['threshold']
        if test_controls:
            control_scores = calculate_anomaly_score(model, features_for(test_controls, final))
            outcome['test_rewrite_control'] = dict(n=len(control_scores), fp=int(np.sum(control_scores >= threshold)),
                                                  fpr=float(np.mean(control_scores >= threshold)))
    integrity = verify_after(rows + controls, dict(before, **test_before),
                             dict(timings, sha_after=[]), [], BASE / 'sha256.json')
    if integrity['equal'] != integrity['images']:
        raise RuntimeError('Tính toàn vẹn thất bại')
    previous = load(BASE / 'v1_before.json')
    current = v1_receipt()
    unchanged = all(current.get(path) == digest for path, digest in previous.items())
    if not unchanged:
        raise RuntimeError('Bằng chứng V1 đã thay đổi')
    historical = load(EVIDENCE / 'evaluation/results.json')
    v1_rows = load(FROZEN)
    validation_old = [row for row in v1_rows if row['split'] == 'validation']
    test_old = [row for row in v1_rows if row['split'] == 'test']
    old_evidence, old_before, old_times, old_errors = read_evidence(validation_old + test_old, tool)
    if old_errors:
        raise RuntimeError(old_errors)
    _, historical_val, historical_val_audit = audit_score(
        v1, features_for(validation_old, old_evidence), truth(validation_old))
    _, historical_test, historical_test_audit = audit_score(
        v1, features_for(test_old, old_evidence), truth(test_old))
    original_test = historical['models'][historical['active']]['test']
    reproduced = all(original_test[k] == historical_test[k] or np.isclose(original_test[k], historical_test[k])
                     for k in ('tp', 'tn', 'fp', 'fn', 'recall', 'f1', 'fpr', 'roc_auc', 'average_precision'))
    if not reproduced:
        raise RuntimeError('Không tái lập độ đo của cấu hình V1 đang dùng')
    old_integrity = verify_after(validation_old + test_old, old_before, old_times, old_errors, BASE / 'v1_score_sha256.json')
    if old_integrity['equal'] != old_integrity['images']:
        raise RuntimeError('Tính toàn vẹn V1 thất bại')
    score_rows = [dict(image_id=row['image_id'], parent_id=row.get('parent_id') or row['image_id'],
                       truth=int(label), v1=float(a), v2=float(b))
                  for row, label, a, b in zip(test, y_test, v1_scores, v2_scores)]
    write_json(BASE / 'test_scores.json', score_rows)
    results = dict(active=MODEL, images=len(rows), dataset={split: sum(r['split'] == split for r in rows) for split in SPLITS},
                   labels={split: dict(Counter(r['label'] for r in rows if r['split'] == split)) for split in SPLITS},
                   models={'IF-V1': v1_outcome, MODEL: v2_outcome}, integrity=integrity, exiftool=version(tool),
                   comparison=paired_bootstrap(test, y_test, v1_scores, v2_scores, v1['threshold'], bundle['threshold']),
                   validation=selection['choice'], sha256=sha, elapsed=perf_counter() - start,
                   v1_preserved_files=len(previous), historical_v1=dict(reproduced=reproduced, validation=historical_val,
                       test=historical_test, validation_audit=historical_val_audit, test_audit=historical_test_audit))
    write_json(published, results)
    print(json.dumps({name: result['test'] for name, result in results['models'].items()}, indent=2))


if __name__ == '__main__':
    main()
