import numpy as np

from core.isolation_forest import extract_features, train_model
from scripts.experiment import metrics
from scripts.v2_experiment import audit_score, constrained_threshold
from scripts.v2_dataset import round_robin


def test_threshold_respects_rewrite_and_main_limits_at_ties():
    labels = np.array([1, 1, 1, 0, 0, 0])
    scores = np.array([.9, .8, .6, .8, .4, .2])
    threshold, result, rewrite = constrained_threshold(labels, scores, [.2, .8, .5, .3], 0, .25)
    assert threshold == .9
    assert result['tp'] == 1
    assert result['fpr'] == 0
    assert rewrite == 0


def test_score_sign_and_inclusive_cutoff():
    name = 'iso'
    rows = [{name: number} for number in (100, 100, 125, 125, 150, 200, 5000)]
    bundle = train_model(rows[:-1], [name])
    bundle['threshold'] = 0.45
    labels = np.array([0, 0, 0, 0, 0, 0, 1])
    scores, result, audit = audit_score(bundle, rows, labels)
    assert all(audit['checks'].values())
    assert np.isclose(result['roc_auc'] + audit['inverse_direction_auc'], 1)
    tied = metrics(np.array([1, 0]), [.7, .6], .7)
    assert tied['tp'] == 1 and tied['fp'] == 0


def test_semantic_features_ignore_filename_and_internal_offsets():
    raw = {'EXIF:ExifIFD:ISO': 100, 'EXIF:ExifIFD:FNumber': 2,
           'EXIF:ExifIFD:ExposureTime': 0.01}
    changed = dict(raw, **{'System:FileName': 'yes.jpg', 'EXIF:IFD1:ThumbnailOffset': 827})
    keys = ('exposure_iso_normalized', 'capture_create_abs_log', 'capture_modify_abs_log', 'gps_capture_abs_log')
    before, after = extract_features(raw), extract_features(changed)
    assert {key: before[key] for key in keys} == {key: after[key] for key in keys}
    assert np.isclose(after['exposure_iso_normalized'], np.log2(400))
    assert after['gps_capture_abs_log'] is None


def test_device_round_robin_uses_each_before_second_parent():
    rows = [dict(image_id=i, device_id=d) for i, d in [('a1', 'a'), ('a2', 'a'), ('b1', 'b')]]
    actual = round_robin(rows)
    assert [row['device_id'] for row in actual] == ['a', 'b', 'a']
