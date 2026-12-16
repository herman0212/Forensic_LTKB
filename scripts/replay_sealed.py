"""Replay the sealed independent VISION test using the shipped model and JPEGs."""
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
from core.sha256 import sha256_file
from forensic_support.demo_profile import load_fp
from forensic_support.v3_1_fp import decision
from main import analyze_images


def document(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def replay(dataset, bundle):
    manifest_path = dataset / 'independent_manifest.json'
    freeze = document(dataset / 'independent_freeze.json')
    if sha256_file(manifest_path) != freeze['manifest_sha256']:
        raise SystemExit('Independent manifest does not match its SHA-256 seal')
    manifest = document(manifest_path)
    rows = manifest['rows'] if isinstance(manifest, dict) else manifest
    saved = document(dataset / 'independent_results.json')
    previous_by_id = {row['image_id']: row for row in saved['per_image']}
    if not len(rows) == len(saved['per_image']) == len(previous_by_id) == 60:
        raise SystemExit('Expected 60 independent JPEGs')
    if len({row['family_id'] for row in rows}) != 20:
        raise SystemExit('Expected 20 independent image families')
    if {row['image_id'] for row in rows} != previous_by_id.keys():
        raise SystemExit('Independent manifest and sealed predictions contain different image IDs')
    policy = saved['selected']
    images = dataset / 'images'
    paths = [images / (row['image_id'] + '.jpg') for row in rows]
    if any(path.parent != images for path in paths):
        raise SystemExit('Invalid image ID in the manifest')
    results = analyze_images(paths, bundle)['results']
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
    return {'files': len(rows), 'families': 20, 'label_score_decision_sha256': 'PASS', 'metrics': metrics}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dataset', type=Path, default=ROOT / 'dataset/independent')
    parser.add_argument('--json', type=Path)
    args = parser.parse_args()
    report = {'independent': replay(args.dataset.resolve(), load_fp())}
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.json:
        args.json.write_text(text + '\n', encoding='utf-8')
    print(text)


if __name__ == '__main__':
    main()
