"""V3 metrics, family-aware intervals and independent evaluation labels."""

from collections import Counter
from itertools import product

import numpy as np
from sklearn.metrics import roc_auc_score

from core.isolation_forest import calculate_anomaly_score, model_features, preprocess_features, reference_for
from scripts.experiment import metrics, truth


def measures(labels, scores, threshold):
    result = metrics(labels, scores, threshold)
    recall, fpr = result['recall'], result['fpr']
    result['specificity'] = None if fpr is None else 1 - fpr
    result['fnr'] = None if recall is None else 1 - recall
    result['balanced_accuracy'] = (recall + 1 - fpr) / 2 if recall is not None and fpr is not None else None
    result['positive_fraction'] = float(np.mean(labels)) if len(labels) else None
    return result


def threshold_grid(labels, scores, rewrite_scores, cap):
    """Among feasible cutoffs maximize balanced accuracy. Larger scores indicate anomalies."""
    scores, rewrite_scores = np.asarray(scores), np.asarray(rewrite_scores)
    compare = np.concatenate([scores, rewrite_scores])
    options = np.unique(np.append(compare, np.nextafter(compare.max(), np.inf)))
    positive, negative = scores[labels == 1], scores[labels == 0]
    if not len(positive) or not len(negative):
        raise ValueError('Đánh giá ngưỡng cần cả lớp dương và lớp âm')
    frontier = []
    for cut in options:
        recall, fpr = float(np.mean(positive >= cut)), float(np.mean(negative >= cut))
        rewrite = float(np.mean(rewrite_scores >= cut)) if len(rewrite_scores) else None
        if fpr <= cap and (rewrite is None or rewrite <= .35):
            frontier.append(((recall - fpr, recall, -fpr, float(cut)), float(cut), rewrite))
    _, cut, rewrite = max(frontier)
    return dict(cut=cut, metrics=measures(labels, scores, cut), rewrite_fpr=rewrite)


def evaluate(bundle, rows, data, controls):
    values = [data[row['image_id']]['v3'] if bundle.get('v3') else data[row['image_id']]['features'] for row in rows]
    score = calculate_anomaly_score(bundle, values)
    y = truth(rows)
    cut = bundle['threshold']
    estimator = bundle['estimator']
    x = preprocess_features(model_features(bundle, values), bundle['preprocessor'])
    raw = estimator.score_samples(x)
    assert np.array_equal(score, -raw)
    assert np.allclose(estimator.decision_function(x), raw - estimator.offset_)
    result = measures(y, score, cut)
    assert np.isclose(result['roc_auc'], roc_auc_score(y, score))
    scoped = {}
    for name, get_group in {
        'scenario': lambda row: row.get('scenario'),
        'difficulty': lambda row: row.get('difficulty'),
        'scenario_difficulty': lambda row: f"{row['scenario']}/{row['difficulty']}" if row.get('scenario') else None,
        'nature': lambda row: row.get('nature') if row['label'] == 'manipulated' else None,
        'class': lambda row: row['label'],
        'action': lambda row: row['transformation_history'][0]['action'] if row.get('transformation_history') else None,
        'gps': lambda row: 'present' if data[row['image_id']]['features']['has_gps'] else 'missing',
        'metadata': lambda row: 'high_missing' if (data[row['image_id']]['features']['missing_metadata_ratio'] or 0) >= .5 else 'other',
        'device': lambda row: row['device_id'],
    }.items():
        region = {}
        keys = {get_group(row) for row in rows} - {None}
        for key in sorted(keys):
            indices = np.asarray([get_group(row) == key for row in rows])
            region[key] = measures(y[indices], score[indices], cut)
            region[key]['families'] = len({row['family_id'] for row, included in zip(rows, indices) if included})
        scoped[name] = region
    matched = [i for i, row in enumerate(rows) if row['label'] == 'manipulated' and
               row.get('nature') in {'explicit_inconsistency', 'plausible_change'}]
    nature = None
    if matched:
        ident = np.asarray([int(rows[i]['nature'] == 'explicit_inconsistency') for i in matched])
        if len(set(ident)) == 2:
            nature = measures(ident, score[matched], cut)
    refs = {}
    if bundle.get('reference_profile'):
        levels = [reference_for(bundle['reference_profile'], row)[0] for row in values]
        for level in sorted(set(levels)):
            mask = np.asarray([item == level for item in levels])
            refs[level] = measures(y[mask], score[mask], cut)
    rewrite = dict(n=0, fpr=None)
    if controls:
        transformed = [data[row['image_id']]['v3' if bundle.get('v3') else 'features'] for row in controls]
        control_scores = calculate_anomaly_score(bundle, transformed)
        rewrite = dict(n=len(control_scores), fp=int(np.sum(control_scores >= cut)),
                       fpr=float(np.mean(control_scores >= cut)))
    rule = np.asarray([int(any(check['status'] == 'conflict' for check in data[row['image_id']]['rules']))
                       for row in rows])
    flags = score >= cut
    comparison = dict(rules=measures(y, rule, .5), union=measures(y, rule | flags, .5),
                      all_positive=measures(y, np.ones(len(y)), .5), all_negative=measures(y, np.zeros(len(y)), .5))
    return score, dict(test=result, feature_count=len(bundle['preprocessor']['order']), groups=scoped,
                       by_scenario=scoped['scenario'], by_profile=refs, rewrite_control=rewrite,
                       explicit_vs_plausible=nature, comparison=comparison, score_audit='PASS')


def group_intervals(rows, first, second, cuts, repeats=300):
    families = {}
    for index, row in enumerate(rows):
        families.setdefault(row['family_id'], []).append(index)
    rng = np.random.default_rng(42)
    labels = truth(rows)
    deltas = {key: [] for key in ('roc_auc', 'recall', 'fpr', 'balanced_accuracy')}
    for _ in range(repeats):
        indices = [i for family in rng.choice(list(families), len(families), replace=True) for i in families[family]]
        a, b = (measures(labels[indices], score[indices], cut) for score, cut in zip((first, second), cuts))
        for key, values in deltas.items():
            if a[key] is not None and b[key] is not None:
                values.append(b[key] - a[key])
    return dict(families=len(families), repeats=repeats, paired_ci95={key: np.quantile(vals, [.025, .975]).tolist()
                for key, vals in deltas.items() if vals})
