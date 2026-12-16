"""Run the prespecified V3 Isolation Forest comparison."""

import json
from collections import Counter
from datetime import datetime, timezone
from time import perf_counter

import numpy as np
from core.exiftool import executable_path, version
from core.isolation_forest import (DEFINITIONS, MODEL_ROOT, PROFILE_DEVIATIONS, V3_ARTIFACT_SENSITIVE, V3_CONFIGS,
                                   build_reference_profile, calculate_anomaly_score, cross_fit_profiles,
                                   extract_v3_features, load_model, model_features, save_model, train_model)
from core.sha256 import sha256_file
from scripts.collect_vision import load
from scripts.experiment import truth
from scripts.experiment_data import read_evidence, verify_after
from scripts.survey_metadata import write_json
from scripts.v3_dataset import BASE, MANIFEST, RECEIPT, TEST, assemble
from scripts.v3_evaluate import evaluate, group_intervals, measures, threshold_grid

TRAINING = BASE / 'training'
RESULTS = BASE / 'evaluation/results.json'
MODEL_DIR = MODEL_ROOT / 'v3'
CAP = .20
MIN_RECALL = .25
SETTINGS = ((100, 'auto', 1.0, True, 'frequency'), (160, .8, .8, True, 'onehot'),
            (100, 'auto', 1.0, False, 'frequency'))


def enrich(evidence):
    for record in evidence.values():
        record['v3'] = extract_v3_features(record['metadata'], record['rules'])


def inputs(rows, evidence):
    return [evidence[row['image_id']]['v3'] for row in rows]


def likely_group(name):
    if name.startswith('profile_'):
        return 'reference'
    if 'gps' in name:
        return 'gps'
    if 'capture' in name or 'timestamp' in name or 'timezone' in name:
        return 'time'
    if name.startswith('device') or name in {'focal_length', 'focal_length_valid'}:
        return 'device'
    if name.startswith('software'):
        return 'software'
    if name in {'file_size', 'image_width', 'image_height', 'aspect_ratio', 'orientation', 'orientation_valid'}:
        return 'image'
    if 'missing' in name or 'count' in name:
        return 'completeness'
    return 'camera'


def chosen_trial(trials):
    # Prefer a meaningful operating point when reachable. Rank discrimination on Validation.
    def objective(trial):
        m = trial['policy']['metrics']
        return (m['recall'] >= MIN_RECALL, m['roc_auc'], m['balanced_accuracy'], m['average_precision'],
                m['recall'], -m['fpr'], -trial['columns'])
    return max(trials, key=objective)


def train_fit(names, selected, train, val, val_labels, rewritten, profile, seed=42):
    trees, samples, feature_fraction, missing, encoding = selected
    bundle = train_model(train, names, prune=True, n_estimators=trees, max_samples=samples,
                         max_features=feature_fraction, random_state=seed,
                         missing_indicators=missing, category_encoding=encoding)
    bundle.update(reference_profile=profile, v3=True, experimental=True)
    vscore = calculate_anomaly_score(bundle, val)
    cscore = calculate_anomaly_score(bundle, rewritten) if rewritten else []
    policy = threshold_grid(val_labels, vscore, cscore, CAP)
    bundle.update(threshold=policy['cut'], validation=policy['metrics'])
    return bundle, dict(vscore=vscore, cscore=cscore, policy=policy, columns=len(bundle['preprocessor']['order']))


def prepare_profile_candidates(train, train_families, sha):
    return {support: (*cross_fit_profiles(train, train_families, support),
                      build_reference_profile(train, train_families, support, sha)) for support in (6, 10)}


def select_models(train_rows, val_rows, controls, evidence, sha):
    train, val, rewrite = (inputs(group, evidence) for group in (train_rows, val_rows, controls))
    train_families = [row['family_id'] for row in train_rows]
    prof = prepare_profile_candidates(train, train_families, sha)
    val_y = truth(val_rows)
    candidates = dict.fromkeys(name for names in V3_CONFIGS.values() for name in names)
    selection_trace, report = {}, {}
    lookup_train = prof[6][0]
    control_parents = {row['image_id']: evidence[row['parent_id']]['v3'] for row in controls}
    full = prof[6][2]
    before = dict(zip(control_parents, model_features(dict(reference_profile=full), list(control_parents.values()))))
    after = dict(zip(control_parents, model_features(dict(reference_profile=full), rewrite)))
    drift = {key: [identity for identity in before if before[identity].get(key) != after[identity].get(key)]
             for key in candidates}
    for key in candidates:
        observed = [row[key] for row in lookup_train if row.get(key) is not None]
        source = PROFILE_DEVIATIONS.get(key, key)
        report[key] = dict(group=likely_group(key), source=DEFINITIONS.get(source, {}).get('source', source),
                           formula=DEFINITIONS.get(source, {}).get('formula', 'Kiểm tra điều kiện hợp lệ hoặc đối chiếu trường'),
                           coverage=len(observed)/len(train), distinct=len(set(observed)),
                           changed_rewrite_control=drift[key], artifact_sensitive=key in V3_ARTIFACT_SENSITIVE,
                           reference='Train cross-fit' if key.startswith('profile_') else None)
    selected_bundles = {}
    for name, keys in V3_CONFIGS.items():
        trials = []
        retained = [key for key in keys if name != 'IF-V3' or
                    (not drift[key] and report[key]['coverage'] >= .30 and report[key]['distinct'] >= 2)]
        if not retained:
            continue
        uses_profile = any(key.startswith('profile_') for key in retained)
        for support in ((6, 10) if uses_profile else (None,)):
            oof, folds, profile = prof[support] if support else (train, [], None)
            for setting in SETTINGS:
                try:
                    bundle, scored = train_fit(retained, setting, oof, val, val_y, rewrite, profile)
                except ValueError:
                    continue
                trials.append(dict(scored, bundle=bundle, support=support, setting=setting, retained=retained))
        if not trials:
            continue
        best = chosen_trial(trials)
        bundle = best['bundle']
        bundle.update(name=name, manifest_sha256=sha, threshold_method='Balanced Accuracy Validation với FPR ≤ 20%',
                      train_families=len(set(train_families)))
        operating = {str(cap): threshold_grid(val_y, best['vscore'], best['cscore'], cap) for cap in (.05, .10, .20)}
        selected_bundles[name] = bundle
        selection_trace[name] = dict(support=best['support'], setting=best['setting'], policy=best['policy'],
            operating_points=operating, columns=bundle['preprocessor']['order'], rejected=bundle['preprocessor']['rejected'],
            retained=retained, candidates=[{key: trial[key] for key in ('columns', 'support', 'setting', 'policy')}
                                           for trial in trials])
    return selected_bundles, selection_trace, report, prof


def planned_diagnostics(bundle, config, prof, train, val, controls, evidence):
    train_in = inputs(train, evidence)
    val_in, rewrite = inputs(val, evidence), inputs(controls, evidence)
    y = truth(val)
    support = config['support']
    oof, _, profile = prof[support] if support else (train_in, [], None)
    keys = [entry['name'] for entry in bundle['preprocessor']['schema']]
    report = dict(ablation={}, seed_stability={})
    for group in ('image', 'time', 'gps', 'device', 'camera', 'software', 'completeness', 'reference'):
        remaining = [key for key in keys if likely_group(key) != group]
        if len(remaining) == len(keys) or not remaining:
            report['ablation'][group] = dict(status='NOT_TESTED', reason='Nhóm không có cột hoặc bỏ nhóm làm mất toàn bộ cột.')
            continue
        _, trial = train_fit(remaining, config['setting'], oof, val_in, y, rewrite, profile)
        report['ablation'][group] = dict(status='TESTED', policy=trial['policy'], inputs=remaining)
    for seed in (42, 73, 101):
        _, trial = train_fit(keys, config['setting'], oof, val_in, y, rewrite, profile, seed)
        report['seed_stability'][str(seed)] = trial['policy']
    return report


def persist(name, bundle):
    path = MODEL_DIR / f'{name}.joblib'
    save_model(path, bundle)
    digest = sha256_file(path)
    receipt = {key: bundle[key] for key in ('name', 'threshold', 'parameters', 'preprocessor', 'validation',
                                            'threshold_method', 'train_families', 'reference_profile', 'experimental')}
    receipt['sha256'] = digest
    write_json(path.with_suffix('.json'), receipt)
    return digest


def main():
    if RESULTS.exists():
        print('Kết quả V3 đã đóng băng.')
        return
    rows = assemble()
    seal = load(RECEIPT)
    controls = load(BASE / 'dataset/rewrite_controls.json')
    legacy = {
        'V1': load_model(MODEL_ROOT / load(MODEL_ROOT / 'active.json')['path']),
        'V2': load_model(MODEL_ROOT / 'v2/IF-V2.joblib'),
    }
    exe = executable_path()
    train = [row for row in rows if row['split'] == 'train']
    val = [row for row in rows if row['split'] == 'validation']
    val_controls = [row for row in controls if row['split'] == 'validation']
    initial = train + val + val_controls
    data, before, times, errors = read_evidence(initial, exe)
    if errors:
        raise ValueError(errors)
    enrich(data)
    freeze = TRAINING / 'selection_frozen.json'
    if freeze.exists():
        frozen = load(freeze)
        if frozen['manifest_sha256'] != seal['sha256']:
            raise ValueError('Snapshot khác biên nhận đã đóng băng')
        bundles = {name: load_model(MODEL_DIR / f'{name}.joblib') for name in frozen['models']}
    else:
        bundles, analyses, feature_report, profiles = select_models(train, val, val_controls, data, seal['train_sha256'])
        if 'IF-V3' not in bundles:
            raise ValueError('Không đủ biến có căn cứ để huấn luyện IF-V3')
        diagnostics = planned_diagnostics(bundles['IF-V3'], analyses['IF-V3'], profiles, train, val, val_controls, data)
        frozen = dict(manifest_sha256=seal['sha256'], train_sha256=seal['train_sha256'],
                      frozen=datetime.now(timezone.utc).isoformat(), models={name: persist(name, bundle)
                      for name, bundle in bundles.items()}, analysis=analyses)
        write_json(BASE / 'profiles/cross_fit.json', {k: value[1] for k, value in profiles.items()})
        write_json(BASE / 'profiles/reference_profile.json', bundles['IF-V3']['reference_profile'])
        write_json(BASE / 'features/selection.json', feature_report)
        write_json(BASE / 'evaluation/diagnostics_validation.json', diagnostics)
        write_json(freeze, frozen)
    # The path below opens Test JPEGs only after profiles, models and thresholds are frozen.
    target = load(TEST, [])
    scope = 'final_test' if target else 'validation_only'
    eval_rows = target or val
    test_controls = [row for row in controls if row['split'] == 'test'] if target else val_controls
    if target:
        extra, checked, _, extra_errors = read_evidence(target + test_controls, exe)
        if extra_errors:
            raise ValueError(extra_errors)
        enrich(extra)
        data.update(extra)
        before.update(checked)
    start = perf_counter()
    outcomes, predictions = {}, {}
    for name, model in dict(legacy, **bundles).items():
        predictions[name], outcomes[name] = evaluate(model, eval_rows, data, test_controls)
    elapsed = perf_counter() - start
    grouped = group_intervals(eval_rows, predictions['IF-BASELINE'], predictions['IF-V3'],
                               (bundles['IF-BASELINE']['threshold'], bundles['IF-V3']['threshold']))
    integrity = verify_after(rows + controls, before, times, errors, BASE / 'dataset/integrity.json')
    if (integrity['equal'] != integrity['images'] or any(sha256_file(BASE.parents[1] / path) != digest
            for path, digest in load(BASE / 'preserved_sha256.json').items())):
        raise ValueError('Kiểm tra bảo toàn không đạt')
    write_json(BASE / 'evaluation/scores.json', [
        dict(image_id=row['image_id'], family=row['family_id'], label=row['label'], scenario=row.get('scenario'),
             difficulty=row.get('difficulty'), nature=row.get('nature'), device=row['device_id'],
             scores={name: float(values[i]) for name, values in predictions.items()})
        for i, row in enumerate(eval_rows)])
    coverage = {split: dict(Counter(row['device_make'].strip().casefold() for row in rows if row['split'] == split and row['label'] == 'original'))
                for split in ('train', 'validation', 'test')}
    summary = dict(scope=scope, active='IF-V3', images=len(rows), integrity=integrity, exiftool=version(exe),
                   dataset={split: sum(row['split'] == split for row in rows) for split in ('train', 'validation', 'test')},
                   family_counts=seal['families'], maker_counts=coverage, models=outcomes, paired=grouped,
                   performance=dict(exif_seconds=sum(entry['seconds'] for entry in times['exiftool_batches']),
                      feature_seconds=sum(times['features']), exif_images=sum(entry['images'] for entry in times['exiftool_batches']),
                      comparison_seconds=elapsed))
    write_json(RESULTS, summary)
    print(json.dumps(dict(scope=scope, result=outcomes['IF-V3']['test']), indent=2))


if __name__ == '__main__':
    main()
