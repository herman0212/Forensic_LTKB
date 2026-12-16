"""Replay the sealed experiments from the verified research snapshot."""
import argparse
import json
import math
import sys
from pathlib import Path

from sklearn.metrics import (
    accuracy_score, balanced_accuracy_score, confusion_matrix, f1_score,
    precision_score, recall_score, roc_auc_score,
)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from forensic_support.demo_profile import load_fp
from forensic_support.v3_1_fp import decision
from main import analyze_images


def document(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def replay(archive, bundle, manifest_path, saved_path, expected_count):
    manifest = document(archive / manifest_path)
    rows = manifest['rows'] if isinstance(manifest, dict) else manifest
    saved = document(archive / saved_path)
    previous_by_id = {row['image_id']: row for row in saved['per_image']}
    if not len(rows) == len(saved['per_image']) == len(previous_by_id) == expected_count:
        raise SystemExit(f'Unexpected sample count in {manifest_path}')
    if {row['image_id'] for row in rows} != previous_by_id.keys():
        raise SystemExit(f'Image ID mismatch in {manifest_path}')
    policy = saved['selected']
    results = analyze_images([archive / row['relative_path'] for row in rows], bundle)['results']
    labels, predictions, ranking = [], [], []
    for row, result in zip(rows, results, strict=True):
        previous = previous_by_id[row['image_id']]
        label = int(row['label'] in ('manipulated', 1))
        model = result['model']
        if not (result['status'] == 'success'
                and result['sha256_before'] == result['sha256_after'] == row['current_sha256']
                and label == previous['label']
                and model['policy'] == policy
                and math.isclose(model['anomaly_score'], previous['score'], abs_tol=1e-12, rel_tol=0)
                and model['alert'] == bool(previous['policy_decisions'][policy])):
            raise SystemExit(f"Replay failed for {row['image_id']}")
        labels.append(label)
        predictions.append(model['alert'])
        # Reuse the sealed policy to distinguish fixed rule decisions from scored samples.
        evidence = model['rule_evidence']
        low = decision(policy, -1, 0, evidence)
        high = decision(policy, 1, 0, evidence)
        ranking.append(model['anomaly_score'] if low != high else (1.0 if low else -1.0))

    tn, fp, fn, tp = confusion_matrix(labels, predictions, labels=[0, 1]).ravel().tolist()
    metrics = {
        'tp': tp, 'tn': tn, 'fp': fp, 'fn': fn,
        'precision': precision_score(labels, predictions, zero_division=0),
        'recall': recall_score(labels, predictions, zero_division=0),
        'f1': f1_score(labels, predictions, zero_division=0),
        'accuracy': accuracy_score(labels, predictions),
        'balanced_accuracy': balanced_accuracy_score(labels, predictions),
        'fpr': fp / (fp + tn),
        'roc_auc': roc_auc_score(labels, ranking),
    }
    for name, value in metrics.items():
        if not math.isclose(value, saved['selected_metrics'][name], abs_tol=1e-12, rel_tol=0):
            raise SystemExit(f'{name} differs from sealed results for {manifest_path}')
    return {'files': len(rows), 'label_score_decision_sha256': 'PASS', 'metrics': metrics}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('snapshot', type=Path, help='Archive snapshot containing outputs and dataset')
    parser.add_argument('--json', type=Path)
    args = parser.parse_args()
    archive = args.snapshot.resolve()
    bundle = load_fp()
    report = {
        'independent': replay(archive, bundle, 'outputs/v3_1_fp/independent_manifest.json',
                              'outputs/v3_1_fp/independent_results.json', 60),
        'regression': replay(archive, bundle, 'outputs/v3_controlled_experiment/manifest.json',
                             'outputs/v3_1_fp/regression_97_3.json', 100),
    }
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.json:
        args.json.write_text(text + '\n', encoding='utf-8')
    print(text)


if __name__ == '__main__':
    main()
