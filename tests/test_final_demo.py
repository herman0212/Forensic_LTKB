from pathlib import Path

from main import analyze_images, conclusion
from forensic_support.demo_profile import load_fp


EXPECTED_COLUMNS = (
    'gps_altitude_valid',
    'has_coordinates',
    'exposure_iso_normalized',
    'exposure_value',
    'orientation_valid',
    'time_capture_create',
    'time_capture_modify',
    'time_create_modify',
    'time_invalid_count',
    'gps_coordinates_invalid',
    'gps_incomplete',
    'gps_altitude_invalid',
    'gps_signed_altitude_log',
    'device_model_make_conflict',
    'device_profile_backoff',
    'v31_profile_aspect_ratio',
    'v31_profile_iso',
    'v31_profile_exposure_time',
    'v31_profile_f_number',
    'v31_profile_focal_length',
    'v31_profile_gps_altitude',
    'v31_profile_exposure_iso_normalized',
)


def test_integrated_fp_uses_frozen_rules_and_preserves_jpeg():
    image = Path(__file__).parent / 'fixtures/minimal.jpg'
    model = load_fp()
    result, = analyze_images([image], model)['results']
    assert result['status'] == 'success'
    assert result['sha256_before'] == result['sha256_after']
    verdict = result['model']
    assert verdict['threshold'] == model['fp_seal']['threshold']
    assert verdict['count'] == len(model['preprocessor']['order']) == 22
    assert tuple(model['preprocessor']['order']) == EXPECTED_COLUMNS
    assert verdict['threshold'] == 0.5460054696191579
    assert set(verdict['rule_evidence']['categories']) == {
        'invalid', 'contradiction', 'missing', 'rare', 'processing'}
    assert conclusion(result) in {'Phát hiện dấu hiệu bất thường', 'Không phát hiện dấu hiệu bất thường',
                                  'Cần kiểm tra bổ sung'}
