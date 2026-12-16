"""Reproduce the 0.248 nature AUC on frozen Validation labels and scores."""

from collections import Counter, defaultdict

import numpy as np
from sklearn.metrics import average_precision_score, roc_auc_score

from core.dataset_variants import SCENARIOS
from core.exiftool import executable_path
from core.isolation_forest import MODEL_ROOT, calculate_anomaly_score, load_model, model_features, preprocess_features
from core.sha256 import sha256_file
from scripts.accept_v3_final import preserved
from scripts.collect_vision import load
from scripts.experiment_data import read_evidence, verify_after
from scripts.prioritize_vision_test import OUT
from scripts.survey_metadata import write_json
from scripts.v3_dataset import BASE as V3_BASE, MANIFEST, verified_nature
from scripts.v3_experiment import enrich


def independent_auc(pos, neg):
    if not len(pos) or not len(neg):
        return None
    comparisons = np.asarray(pos)[:, None] - np.asarray(neg)[None, :]
    return float(np.mean((comparisons > 0) + .5 * (comparisons == 0)))


def describe(values):
    return dict(n=len(values), p10_p50_p90=np.quantile(values, [.1, .5, .9]).tolist() if len(values) else [])


def within_scenario(rows, score):
    stats = {}
    for scenario in SCENARIOS:
        these = [row for row in rows if row['scenario'] == scenario]
        pos = [score[row['image_id']] for row in these if row['nature'] == 'explicit_inconsistency']
        neg = [score[row['image_id']] for row in these if row['nature'] == 'plausible_change']
        stats[scenario] = dict(explicit=describe(pos), plausible=describe(neg), auc=independent_auc(pos, neg),
                               all_nature=dict(Counter(row['nature'] for row in these)))
    return stats


def bootstrapped(rows, score):
    groups = defaultdict(list)
    for row in rows:
        groups[row['family_id']].append(row)
    rng = np.random.default_rng(42)
    aucs = []
    for _ in range(1000):
        sampled = [row for family in rng.choice(list(groups), len(groups), replace=True) for row in groups[family]]
        pos = [score[row['image_id']] for row in sampled if row['nature'] == 'explicit_inconsistency']
        neg = [score[row['image_id']] for row in sampled if row['nature'] == 'plausible_change']
        auc = independent_auc(pos, neg)
        if auc is not None:
            aucs.append(auc)
    return dict(families=len(groups), repetitions_used=len(aucs), ci95=np.quantile(aucs, [.025,.975]).tolist() if aucs else [])


def main():
    preserved()
    rows = [row for row in load(MANIFEST) if row['split'] == 'validation']
    manip = [row for row in rows if row['label'] == 'manipulated']
    controls = [row for row in load(V3_BASE/'dataset/rewrite_controls.json') if row['split'] == 'validation']
    evidence, prepared, elapsed, errors = read_evidence(rows+controls, executable_path())
    if errors:
        raise ValueError(errors)
    enrich(evidence)
    saved = load(V3_BASE/'evaluation/scores.json')
    archived_scores = {row['image_id']: row['scores'] for row in saved}
    assert set(archived_scores) == {row['image_id'] for row in rows}
    model_dir = MODEL_ROOT / 'v3'
    bundle = load_model(model_dir/'IF-V3.joblib')
    matrix = [evidence[row['image_id']]['v3'] for row in rows]
    parsed = preprocess_features(model_features(bundle, matrix), bundle['preprocessor'])
    raw = bundle['estimator'].score_samples(parsed)
    scores = calculate_anomaly_score(bundle, matrix)
    score_sign = np.array_equal(scores, -raw)
    assert score_sign
    score_by_id = {row['image_id']: float(score) for row, score in zip(rows, scores)}
    replay_error = max(abs(value - archived_scores[image]['IF-V3']) for image, value in score_by_id.items())
    assert replay_error <= 1e-12
    for row in manip:
        parent = evidence[row['parent_id']]['metadata']
        signed = evidence[row['image_id']]['metadata']
        observed_nature, _ = verified_nature(row, parent, signed)
        assert observed_nature == row['nature']
    positives = [r for r in manip if r['nature'] == 'explicit_inconsistency']
    negatives = [r for r in manip if r['nature'] == 'plausible_change']
    subset = positives + negatives
    y = np.asarray([1]*len(positives) + [0]*len(negatives))
    outcomes = {}
    for name in ('IF-BASELINE','IF-RAW','IF-RELATION','IF-PROFILE','IF-V3'):
        comparison = load_model(model_dir/f'{name}.joblib')
        vals = calculate_anomaly_score(comparison, [evidence[row['image_id']]['v3'] for row in subset])
        auc = float(roc_auc_score(y, vals))
        direct = independent_auc(vals[:len(positives)], vals[len(positives):])
        assert np.isclose(auc, direct) and all(np.isclose(value, archived_scores[row['image_id']][name])
                                             for row, value in zip(subset, vals))
        outcomes[name] = dict(auc=auc, pairwise_auc=direct, ap=float(average_precision_score(y, vals)),
                              explicit=describe(vals[:len(positives)]), plausible=describe(vals[len(positives):]))
    published = load(V3_BASE/'evaluation/results.json')['models']['IF-V3']['explicit_vs_plausible']['roc_auc']
    assert np.isclose(outcomes['IF-V3']['auc'], published)
    rule = [int(any(d['status']=='conflict' for d in evidence[row['image_id']]['rules'])) for row in subset]
    grouped = {}
    for label, selected in {'explicit': positives, 'plausible': negatives, 'rewrite': controls,
                            'source': [row for row in rows if row['label']=='original'],
                            'benign': [row for row in rows if row['label']=='benign_processed']}.items():
        features = [evidence[row['image_id']]['v3'] for row in selected]
        computed = calculate_anomaly_score(bundle, features)
        metadata_missing = [evidence[row['image_id']]['features']['missing_metadata_ratio'] for row in selected]
        metadata_missing = [number for number in metadata_missing if number is not None]
        grouped[label] = dict(scores=describe(computed), high_missing=sum(v >= .5 for v in metadata_missing),
                              median_missing=float(np.median(metadata_missing)) if metadata_missing else None,
                              flagged=int(np.sum(computed >= bundle['threshold'])))
    artifact = load(V3_BASE/'dataset/tool_artifacts.json')
    changes = Counter((key.rsplit(':',1)[-1], value['category']) for delta in artifact['deltas'].values()
                      for key, value in delta.items() if value['category'] in {'internal_layout','unrequested_embedded'})
    integrity = verify_after(rows + controls, prepared, elapsed, errors, OUT/'nature_audit/integrity.json')
    if integrity['images'] != integrity['equal']:
        raise ValueError('SHA-256 trước và sau kiểm toán mâu thuẫn không khớp')
    write_json(OUT/'nature_audit/results.json', dict(
        split='v3_validation_only', positive='explicit_inconsistency', negative='plausible_change',
        full_manipulated=len(manip), retained=len(subset), all_nature=dict(Counter(row['nature'] for row in manip)),
        saved_auc=published, replay_auc=outcomes['IF-V3']['auc'], score_sign_verified=bool(score_sign),
        max_score_replay_error=replay_error, labels_rechecked=len(manip), models=outcomes,
        rule=dict(explicit_flags=sum(rule[:len(positives)]), plausible_flags=sum(rule[len(positives):])),
        by_scenario=within_scenario(manip, score_by_id), groups=grouped, bootstrap=bootstrapped(subset, score_by_id),
        artifacts=[dict(tag=tag, category=kind, count=count) for (tag,kind),count in changes.most_common()],
        integrity=integrity, preserved=preserved()))
    print(f'AUC đã tái lập {published:.6f}, {len(positives)} dương / {len(negatives)} âm, {len(manip)} nhãn đối chiếu.')


if __name__ == '__main__':
    main()
