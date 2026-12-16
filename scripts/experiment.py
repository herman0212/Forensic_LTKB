"""Thực nghiệm TN01–TN08 trên snapshot VISION có kiểm toán."""

import argparse
from collections import Counter
from datetime import datetime
from pathlib import Path
from statistics import mean
from time import perf_counter

import numpy as np
from sklearn.metrics import average_precision_score, confusion_matrix, roc_auc_score

from core.exiftool import executable_path, version
from core.isolation_forest import CONFIGS, DEFINITIONS, MODEL_ROOT, calculate_anomaly_score, save_model, train_model
from core.sha256 import sha256_file
from scripts.experiment_data import EVIDENCE, FROZEN, freeze_dataset, read_evidence, verify_after
from scripts.survey_metadata import write_json
from scripts.collect_vision import LOCAL_ZONE, load

GRID = ((100, 'auto', 1.0), (200, 'auto', .75), (200, .75, 1.0))


def truth(rows):
    return np.asarray([row['label'] == 'manipulated' for row in rows], dtype=int)


def metrics(y, scores, threshold):
    p = np.asarray(scores) >= threshold
    tn, fp, fn, tp = map(int, confusion_matrix(y, p, labels=[0, 1]).ravel())
    ratio = lambda a, b: a / b if b else None
    return dict(n=len(y), tp=tp, tn=tn, fp=fp, fn=fn, precision=ratio(tp, tp + fp), recall=ratio(tp, tp + fn),
                f1=ratio(2 * tp, 2 * tp + fn + fp), accuracy=ratio(tn + tp, len(y)), fpr=ratio(fp, tn + fp),
                roc_auc=float(roc_auc_score(y, scores)) if len(set(y)) == 2 else None,
                average_precision=float(average_precision_score(y, scores)) if len(set(y)) == 2 else None)


def calibrate(y, scores):
    # Cùng mục tiêu cho ba cấu hình: F1 Validation, ưu tiên ít báo động giả khi hòa.
    options = sorted(set(map(float, scores)) | {float(np.nextafter(max(scores), np.inf))})
    def objective(cut):
        binary = scores >= cut
        tp = np.count_nonzero(binary & (y == 1))
        fp = np.count_nonzero(binary & (y == 0))
        fn = np.count_nonzero(~binary & (y == 1))
        return (2 * tp / (2 * tp + fp + fn), -fp, cut)
    return max(options, key=objective)


def values(rows, evidence):
    return [evidence[row['image_id']]['features'] for row in rows]


def statistics_by(rows, y, scores, threshold, label):
    keys = {label(row) for row in rows}
    output = {}
    for key in sorted(key for key in keys if key is not None):
        inds = np.array([label(row) == key for row in rows])
        output[key] = metrics(y[inds], scores[inds], threshold)
    return output


def select(name, features, train, val, y_val, sha, seed=42):
    trials = []
    for count, max_samples, max_features in GRID:
        params = dict(n_estimators=count, max_samples=max_samples, max_features=max_features)
        model = train_model(train, features, random_state=seed, prune=name != 'IF-BASELINE', **params)
        score = calculate_anomaly_score(model, val)
        threshold = calibrate(y_val, score)
        outcome = metrics(y_val, score, threshold)
        trials.append((model, threshold, outcome, params))
    selected, threshold, outcome, _ = max(trials, key=lambda entry: (entry[2]['f1'], -entry[2]['fpr']))
    selected.update(name=name, threshold=threshold, manifest_sha256=sha, validation=outcome,
                    threshold_method='Tối đa F1 trên Validation, ưu tiên FPR thấp khi hòa')
    record = [dict(validation=trial[2], parameters=trial[3], threshold=trial[1]) for trial in trials]
    return selected, record


def planned_ablations(enhanced, train, val, y_val):
    fields = [row['name'] for row in enhanced['preprocessor']['schema']]
    result = {}
    for group in sorted({spec['group'] for spec in DEFINITIONS.values()}):
        remaining = [name for name in fields if DEFINITIONS[name]['group'] != group]
        if not remaining or len(remaining) == len(fields):
            result[group] = None
            continue
        candidate = train_model(train, remaining, **enhanced['parameters'])
        candidate['threshold'] = calibrate(y_val, calculate_anomaly_score(candidate, val))
        result[group] = candidate
    return result


def persist(bundle):
    path = MODEL_ROOT / (bundle['name'] + '.joblib')
    save_model(path, bundle)
    receipt = {key: bundle[key] for key in ('name', 'threshold', 'parameters', 'preprocessor',
                                            'sklearn', 'manifest_sha256', 'threshold_method', 'validation')}
    receipt.update(sha256=sha256_file(path), versions=dict(numpy=np.__version__))
    write_json(path.with_suffix('.json'), receipt)
    return receipt


def run():
    rows, sha = freeze_dataset()
    start = perf_counter()
    tool = executable_path()
    controls = [dict(row, relative_path=row['relative_path'], current_sha256=row['sha256'], label='rewrite_control')
                for row in load(FROZEN.with_name('rewrite_controls.json'), [])]
    metadata, prepared, times, errors = read_evidence(rows + controls, tool)
    try:
        run_analysis(rows, controls, sha, metadata, prepared, times, errors, tool, start)
    finally:
        verify_after(rows + controls, prepared, times, errors)


def run_analysis(rows, controls, sha, metadata, prepared, times, errors, tool, started):
    if errors or len(metadata) != len(rows) + len(controls):
        raise ValueError(f'Ảnh lỗi bị ghi nhận trong nhật ký toàn vẹn. Số lỗi {len(errors)}.')
    train, val, test = ([row for row in rows if row['split'] == split] for split in ('train', 'validation', 'test'))
    training = values(train, metadata)
    validation = values(val, metadata)
    y_val = truth(val)
    bundles, choices = {}, {}
    fit_start = perf_counter()
    for name, fields in CONFIGS.items():
        bundles[name], choices[name] = select(name, fields, training, validation, y_val, sha)
    enhanced = bundles['IF-ENHANCED']
    ablations = planned_ablations(enhanced, training, validation, y_val)
    stability = []
    for seed in (42, 73, 101):
        params = dict(enhanced['parameters'], random_state=seed)
        model = train_model(training, CONFIGS['IF-ENHANCED'], prune=True, **params)
        scores = calculate_anomaly_score(model, validation)
        stability.append(dict(seed=seed, validation=metrics(y_val, scores, calibrate(y_val, scores))))
    active = max(bundles, key=lambda key: (bundles[key]['validation']['f1'], -bundles[key]['validation']['fpr']))
    chosen = bundles[active]
    # Mọi nhánh mô hình và ngưỡng đã cố định trước khi chuyển đặc trưng Test vào mô hình.
    test_values, y_test = values(test, metadata), truth(test)
    by_parent = {row['image_id']: row for row in rows}

    def device(row):
        parent = by_parent[row.get('parent_id') or row['image_id']]
        return (parent.get('device_make'), parent.get('device_model'))

    train_devices = {device(row) for row in train if all(device(row))}
    unseen = lambda row: 'mẫu chưa thấy' if all(device(row)) and device(row) not in train_devices else 'mẫu đã thấy hoặc thiếu'
    benign_kind = lambda row: row['transformation_history'][0]['action'] if row['label'] == 'benign_processed' else None
    with_gps = lambda row: 'thiếu GPS' if metadata[row['image_id']]['features']['has_gps'] == 0 else 'có GPS'
    fit_time = perf_counter() - fit_start
    models, per_image = {}, {}
    scoring = {}
    for name, bundle in bundles.items():
        mark = perf_counter()
        scores = calculate_anomaly_score(bundle, test_values)
        scoring[name] = perf_counter() - mark
        cut = bundle['threshold']
        models[name] = dict(
            test=metrics(y_test, scores, cut), validation=bundle['validation'], threshold=cut,
            feature_count=len(bundle['preprocessor']['order']), original_features=len(bundle['preprocessor']['schema']),
            by_scenario=statistics_by(test, y_test, scores, cut, lambda row: row.get('scenario')),
            by_difficulty=statistics_by(test, y_test, scores, cut, lambda row: row.get('difficulty')),
            by_scenario_difficulty=statistics_by(test, y_test, scores, cut,
                                                lambda row: f"{row['scenario']} / {row['difficulty']}" if row.get('scenario') else None),
            by_label=statistics_by(test, y_test, scores, cut, lambda row: row['label']),
            by_benign=statistics_by(test, y_test, scores, cut, benign_kind),
            by_device=statistics_by(test, y_test, scores, cut, unseen),
            by_model=statistics_by(test, y_test, scores, cut, lambda row: ' / '.join(device(row)) if all(device(row)) else None),
            by_missing_gps=statistics_by(test, y_test, scores, cut, with_gps),
            rewrite_control=(metrics(np.zeros(len(controls), dtype=int),
                                     calculate_anomaly_score(bundle, values(controls, metadata)), cut) if controls else None))
        per_image[name] = scores.tolist()
    rule_values = np.array([sum(rule['status'] == 'conflict' for rule in metadata[row['image_id']]['rules'])
                            for row in test])
    combo = np.asarray(per_image[active]) + (rule_values > 0) * 1.0
    rules = dict(only_rules=metrics(y_test, rule_values, 1),
                 only_model=models[active]['test'], union=metrics(y_test, combo, chosen['threshold']))
    drops = {group: metrics(y_test, calculate_anomaly_score(model, test_values), model['threshold'])
             if model else None for group, model in ablations.items()}
    import platform
    per_image_info = [{key: row.get(key) for key in ('image_id', 'parent_id', 'label', 'scenario', 'difficulty')}
                      for row in test]
    totals = verify_after(rows + controls, prepared, times, errors)
    if totals['changed'] or totals['unverified'] or totals['failed']:
        raise ValueError('Chứng cứ không vượt qua SHA-256 sau thực nghiệm.')
    specs = {name: persist(model) for name, model in bundles.items()}
    write_json(MODEL_ROOT / 'active.json', dict(name=active, path=f'{active}.joblib', sha256=specs[active]['sha256']))
    write_json(EVIDENCE / 'training/models.json', dict(manifest_sha256=sha, active=active, models=specs, validation_grid=choices))
    summary = dict(dataset=Counter(row['split'] for row in rows),
                   labels={split: dict(Counter(row['label'] for row in entries))
                           for split, entries in [('train', train), ('validation', val), ('test', test)]},
                   images=len(rows), controls=len(controls), active=active, manifest_sha256=sha, models=models,
                   labels_test=y_test.tolist(), scores_test=per_image, test_rows=per_image_info,
                   rules=rules, stability=stability, ablation=drops, integrity=totals,
                   timing=dict(stages={key: mean(numbers) for key, numbers in times.items() if numbers and key != 'exiftool_batches'},
                               exiftool_batches=times['exiftool_batches'], fit_seconds=fit_time, test_scoring_seconds=scoring,
                               full_seconds=perf_counter() - started),
                   hardware=dict(system=platform.platform(), architecture=platform.machine(), cpu=platform.processor(),
                                 python=platform.python_version(), exiftool=version(tool)))
    write_json(EVIDENCE / 'evaluation/results.json', summary)
    write_json(EVIDENCE / 'metadata/coverage.json', dict(
        rows=len(metadata), groups=dict(Counter(key.split(':')[0] for row in metadata.values()
                                                for key in row['metadata'] if ':' in key))))
    print(f'{len(rows)} ảnh, {len(controls)} rewrite-control. Cấu hình thắng trên Validation: {active}.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--freeze-only', action='store_true')
    args = parser.parse_args()
    if args.freeze_only:
        rows, digest = freeze_dataset()
        print(f'{len(rows)} ảnh, snapshot SHA-256 {digest}')
        return
    run()


if __name__ == '__main__':
    main()

