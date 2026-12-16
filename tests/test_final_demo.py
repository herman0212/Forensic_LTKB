from pathlib import Path

from main import active_model, analyze_images, conclusion


def test_integrated_fp_uses_frozen_rules_and_preserves_jpeg():
    image = Path(__file__).parent / 'fixtures/minimal.jpg'
    model = active_model('V3.1-FP')
    result, = analyze_images([image], model)['results']
    assert result['status'] == 'success'
    assert result['sha256_before'] == result['sha256_after']
    verdict = result['model']
    assert verdict['threshold'] == model['fp_seal']['threshold']
    assert verdict['count'] == len(model['preprocessor']['order'])
    assert set(verdict['rule_evidence']['categories']) == {
        'invalid', 'contradiction', 'missing', 'rare', 'processing'}
    assert conclusion(result) in {'Phát hiện dấu hiệu bất thường', 'Không phát hiện dấu hiệu bất thường',
                                  'Cần kiểm tra bổ sung'}
