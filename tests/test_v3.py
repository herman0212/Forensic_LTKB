from pathlib import Path

import numpy as np
import pytest

from core.isolation_forest import (apply_reference_profile, build_reference_profile, calculate_anomaly_score,
                                   cross_fit_profiles, extract_v3_features, fit_preprocessor, load_model,
                                   predict_anomaly, preprocess_features, reference_deviation, reference_for,
                                   save_model, train_model)
from core.sha256 import sha256_file
from scripts.v3_dataset import group_families, verified_nature
from scripts.v3_evaluate import measures, threshold_grid
from scripts.survey_metadata import write_json


def row(iso, make='apple', model='a'):
    return dict(iso=iso, _make=make, _model=model)


def test_reference_statistics_and_constant_fallback():
    profile = build_reference_profile([row(x) for x in (100, 200, 300, 400, 500)],
                                      list('abcde'), min_support=5, train_sha256='test')
    stat = profile['global_profile']['numeric']['iso']
    assert (stat['median'], stat['q1'], stat['q3'], stat['iqr'], stat['mad']) == (300, 200, 400, 200, 100)
    assert stat['presence'] == 1 and profile['train_sha256'] == 'test'
    assert reference_deviation(300, stat) == 0
    assert reference_deviation(float('inf'), stat) is None
    assert reference_deviation(None, stat) is None
    constant = dict(stat, iqr=0, mad=0)
    assert reference_deviation(300, constant) == 0
    assert reference_deviation(500, constant) == 1


def test_model_then_make_then_global_and_sparse_field():
    rows = [row(150)] * 6 + [row(350, model='b')] * 2 + [row(None, 'sony', 'c')] * 5
    profile = build_reference_profile(rows, list(range(len(rows))), 5)
    assert reference_for(profile, row(150))[0] == 'model'
    assert reference_for(profile, row(150, model='new'))[0] == 'make'
    assert reference_for(profile, row(150, make='unknown'))[0] == 'global'
    assert apply_reference_profile(profile, row(150, 'sony', 'c'))['profile_iso'] == 0
    assert apply_reference_profile(profile, row(None))['profile_iso'] is None


def test_support_is_independent_families_and_cross_fit_is_exclusive():
    rows = [row(i) for i in range(12)]
    family = [f'f{i//2}' for i in range(12)]
    transformed, folds = cross_fit_profiles(rows, family, min_support=4, folds=3)
    for fold in folds:
        assert not set(fold['held_families']) & set(fold['fitting_families'])
    assert len(transformed) == len(rows)
    profile = build_reference_profile(rows, ['same']*12, 4)
    assert profile['models'] == {} and profile['global_profile']['support'] == 1


def test_held_values_do_not_update_reference_profile():
    train = [row(100+i) for i in range(6)]
    profile = build_reference_profile(train, list(range(len(train))), 5)
    assert profile['global_profile']['numeric']['iso']['median'] == 102.5
    changed = apply_reference_profile(profile, row(900000, make='unseen'))
    assert changed['profile_iso'] > 0 and profile['global_profile']['numeric']['iso']['median'] == 102.5


def test_family_groups_include_burst_and_near_similarity():
    from datetime import datetime, timedelta
    identities = ['D01_I_nat_0010', 'D01_I_nat_0011', 'D02_I_nat_0050']
    rows = [dict(image_id=identity, device_id=identity[:3]) for identity in identities]
    time = datetime(2017, 1, 1)
    groups, edges = group_families(rows, dict(zip(identities, [255, 0xFFFFFF, 0xFFFFFF])),
                                   dict(zip(identities, [time, time+timedelta(seconds=1), time])))
    assert len(set(groups.values())) == 1
    assert any(edge['burst'] for edge in edges)


def test_nature_verified_from_sources_not_model():
    before = {f'EXIF:ExifIFD:{tag}': '2017:01:02 01:02:03' for tag in ('CreateDate', 'DateTimeOriginal', 'ModifyDate')}
    after = dict(before, **{'EXIF:ExifIFD:DateTimeOriginal': '2018:01:02 01:02:03'})
    assert verified_nature({'scenario': 'M01'}, before, after)[0] == 'explicit_inconsistency'
    assert verified_nature({'scenario': 'M05'}, before, {})[0] == 'metadata_removal'
    assert verified_nature({'scenario': 'M02'}, before, after)[0] == 'plausible_change'


def test_time_and_gps_relations_with_partial_metadata():
    raw = {'EXIF:ExifIFD:DateTimeOriginal': '2017:01:02 01:02:03', 'EXIF:ExifIFD:CreateDate': '2017:01:01 01:02:03',
           'EXIF:GPS:GPSLatitude': 10}
    features = extract_v3_features(raw)
    assert features['create_precedes_capture'] == 1
    assert features['gps_capture_abs_log'] is None
    assert features['gps_pair_complete'] == 0


def test_preprocessor_order_and_unknown_category():
    source = [{'orientation': 1, 'iso': 150}, {'orientation': 6, 'iso': None}]
    dev = fit_preprocessor(source, ['orientation', 'iso'], category_encoding='onehot')
    assert dev['order'] == ['orientation=1', 'orientation=6', 'iso', 'iso__missing']
    assert preprocess_features([{'orientation': 8}], dev).tolist() == [[0, 0, 150, 1]]


def test_threshold_metrics_and_rewrite_limit():
    labels, scores = np.array([0, 0, 1, 1]), np.array([.10, .30, .55, .80])
    selected = threshold_grid(labels, scores, [.2, .9], 0.20)
    assert selected['rewrite_fpr'] == 0
    independent = measures(labels, scores, .5)
    assert (independent['tp'], independent['tn'], independent['fp'], independent['fn']) == (2, 2, 0, 0)
    assert independent['balanced_accuracy'] == independent['specificity'] == 1


def test_reference_bundle_round_trip_and_same_score(tmp_path, monkeypatch):
    import core.isolation_forest as module
    raw = [row(90 + i*23) for i in range(10)]
    profile = build_reference_profile(raw, list(range(len(raw))), 5)
    matrix = [apply_reference_profile(profile, v) for v in raw]
    bundle = train_model(matrix, ['profile_iso'])
    bundle.update(threshold=.6, reference_profile=profile, experimental=True, v3=True)
    path = tmp_path / 'model.joblib'
    monkeypatch.setattr(module, 'MODEL_ROOT', tmp_path)
    save_model(path, bundle)
    write_json(path.with_suffix('.json'), dict(sha256=sha256_file(path)))
    recovered = load_model(path)
    predicted = predict_anomaly(recovered, row(451))
    assert predicted['reference_profile']['level'] == 'model'
    assert predicted['anomaly_score'] == pytest.approx(float(calculate_anomaly_score(bundle, [row(451)])[0]))
    root = Path(__file__).resolve().parents[1]
    assert {p.name for p in (root / 'core').glob('*.py')} == {'__init__.py', 'sha256.py', 'exiftool.py', 'isolation_forest.py'}
