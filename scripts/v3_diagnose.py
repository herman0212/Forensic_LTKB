"""Reproduce V2 behavior using only its Train and Validation partitions."""

from collections import Counter

import numpy as np

from core.exiftool import executable_path, numeric
from core.isolation_forest import (BASELINE, MODEL_ROOT, calculate_anomaly_score, load_model, train_model)
from scripts.collect_vision import load
from scripts.experiment import truth
from scripts.experiment_data import read_evidence, verify_after
from scripts.survey_metadata import write_json
from scripts.v2_dataset import BASE as V2_BASE, MANIFEST as V2_MANIFEST
from scripts.v2_experiment import audit_score
from scripts.v3_dataset import BASE
from scripts.v3_evaluate import measures, threshold_grid


def main():
    rows = [row for row in load(V2_MANIFEST) if row['split'] != 'test']
    train = [row for row in rows if row['split'] == 'train']
    val = [row for row in rows if row['split'] == 'validation']
    controls = [row for row in load(V2_BASE / 'rewrite_controls.json') if row['split'] == 'validation']
    evidence, prepared, times, errors = read_evidence(rows + controls, executable_path())
    if errors:
        raise RuntimeError(errors)

    def features(row):
        return evidence[row['image_id']]['features']

    train_in, val_in, control_in = ([features(row) for row in group] for group in (train, val, controls))
    y = truth(val)
    v2 = load_model(MODEL_ROOT / 'v2/IF-V2.joblib')
    scores, summary, audited = audit_score(v2, val_in, y)
    cut = v2['threshold']
    rewrite_scores = calculate_anomaly_score(v2, control_in)
    groups = {}
    for name, group_key in {
        'label': lambda row: row['label'],
        'scenario': lambda row: row.get('scenario'),
        'difficulty': lambda row: row.get('difficulty'),
        'make_model': lambda row: f"{row['device_make']} / {row['device_model']}",
        'missing': lambda row: '≥ 0,5' if (features(row)['missing_metadata_ratio'] or 0) >= .5 else '< 0,5',
        'action': lambda row: row['transformation_history'][0]['action'] if row.get('transformation_history') else None,
    }.items():
        groups[name] = {}
        for group in sorted({group_key(row) for row in val} - {None}):
            mask = np.asarray([group_key(row) == group for row in val])
            stat = measures(y[mask], scores[mask], cut)
            stat['quantiles'] = np.quantile(scores[mask], [.1, .5, .9]).tolist()
            groups[name][group] = stat
    names = [spec['name'] for spec in v2['preprocessor']['schema']]
    alternatives = {
        'size_only': BASELINE,
        'v2_physical': names,
        'physical_plus_size': list(names) + list(BASELINE),
        'physical_plus_device_frequency': list(names) + ['device_model_frequency'],
    }
    variants = {}
    for name, columns in alternatives.items():
        model = train_model(train_in, columns, prune=True)
        prediction = calculate_anomaly_score(model, val_in)
        rewrite = calculate_anomaly_score(model, control_in)
        variants[name] = threshold_grid(y, prediction, rewrite, .20)
    coverage = {
        key: [sum(row.get(key) is not None for row in group) / len(group) for group in (train_in, val_in)]
        for key in keys_or_all(train_in)
    }
    correlations = []
    for i, first in enumerate(names):
        for second in names[i+1:]:
            pairs = [(a, b) for row in train_in if (a := numeric(row.get(first))) is not None
                     and (b := numeric(row.get(second))) is not None]
            if len(pairs) > 3:
                a, b = np.asarray(pairs).T
                if a.std() > 0 and b.std() > 0:
                    correlations.append(dict(a=first, b=second, n=len(pairs), r=float(np.corrcoef(a, b)[0, 1])))
    correlations.sort(key=lambda row: abs(row['r']), reverse=True)
    train_models = {tuple(row['model_key']) for row in train}
    val_original = [row for row in val if row['label'] == 'original']
    novel = sum(tuple(row['model_key']) not in train_models for row in val_original)
    clusters = Counter(row.get('parent_id') or row['image_id'] for row in val)
    integrity = verify_after(rows + controls, prepared, times, errors, BASE / 'evaluation/v2_dev_integrity.json')
    if integrity['equal'] != integrity['images']:
        raise ValueError('SHA-256 V2 đổi trong chẩn đoán')
    results = dict(scope='V2 train and validation only', metrics=summary, audit=audited, threshold=cut, groups=groups,
                   alternatives=variants, coverage=coverage, correlations=correlations, unseen_val_original=novel,
                   val_originals=len(val_original), families=len(clusters), max_files_in_family=max(clusters.values()),
                   rewrite=dict(n=len(controls), flagged=int(np.sum(rewrite_scores >= cut))),
                   train_make_model=len(train_models), integrity=integrity)
    write_json(BASE / 'evaluation/v2_root_cause.json', results)


def keys_or_all(rows):
    return sorted(set().union(*(row.keys() for row in rows)))


if __name__ == '__main__':
    main()
