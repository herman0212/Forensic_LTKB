"""Adapter from the sealed V3.1-FP policy to the shared application report."""
import json
from pathlib import Path

from core.isolation_forest import MODEL_ROOT, load_model, predict_anomaly
from core.sha256 import sha256_file
from forensic_support.v3_1 import signals, transform
from forensic_support.v3_1_fp import alert_level, decision

ROOT = Path(__file__).resolve().parents[1]
POLICY = ROOT / 'config/fp_policy.json'
FP_MODEL = MODEL_ROOT / 'v3_1/IF-V3.1.joblib'
RULES = Path(__file__).with_name('v3_1_fp.py')
LEVELS = {
    'structural': 'Lỗi cấu trúc metadata',
    'corroborated_review': 'Dấu hiệu metadata có căn cứ đối chiếu',
    'statistical_review': 'Điểm thống kê vượt ngưỡng',
    'information': 'Thông tin cần đối chiếu',
    'none': 'Không có cảnh báo',
}
CATEGORIES = {
    'invalid': 'Không hợp lệ',
    'contradiction': 'Không nhất quán',
    'missing': 'Thiếu dữ liệu',
    'rare': 'Hiếm hoặc cần ngữ cảnh',
    'processing': 'Thông tin xử lý',
}
REASONS = {
    'altitude_pair_incomplete': 'Thiếu độ cao hoặc tham chiếu độ cao GPS',
    'altitude_ref_invalid': 'Tham chiếu độ cao GPS ngoài miền mã',
    'orphan_altitude_ref_invalid': 'Mã tham chiếu độ cao sai kiểu hoặc miền và không có giá trị độ cao',
    'multiple_altitude_references': 'Có nhiều tham chiếu độ cao GPS',
    'altitude_magnitude_invalid': 'Độ lớn của độ cao GPS không hợp lệ',
    'coordinate_domain': 'Tọa độ GPS ngoài miền hợp lệ',
    'hemisphere_reference': 'Thiếu tham chiếu bán cầu',
    'hemisphere_reference_invalid': 'Tham chiếu bán cầu không hợp lệ',
    'coordinate_sign_conflict': 'Dấu tọa độ mâu thuẫn với tham chiếu bán cầu',
    'coordinate_pair_incomplete': 'Cặp tọa độ GPS thiếu một phần',
    'time_invalid': 'Thời gian EXIF hoặc múi giờ không đọc được',
    'cross_container_device': 'Khai báo thiết bị giữa EXIF và XMP khác nhau',
    'time_inconsistent': 'Các mốc thời gian cần đối chiếu',
    'gps_clock_gap': 'Đồng hồ GPS và thời gian chụp chênh lệch lớn',
    'device_pair_review': 'Cặp hãng và mẫu máy khác hồ sơ Train',
    'gps_altitude_review': 'Độ cao GPS cần đối chiếu ngữ cảnh',
    'declared_edit_history_unverified': 'Metadata có khai báo lịch sử xử lý',
}


def load_fp():
    seal = json.loads(POLICY.read_text(encoding='utf-8'))
    if sha256_file(FP_MODEL) != seal['model_sha256'] or sha256_file(RULES) != seal['schema_sha256']:
        raise ValueError('Mô hình hoặc luật V3.1-FP không khớp biên nhận SHA-256.')
    if sha256_file(ROOT / 'forensic_support/v3_1.py') != seal['feature_source_sha256']:
        raise ValueError('Mã đặc trưng V3.1 không khớp biên nhận SHA-256.')
    return {**load_model(FP_MODEL), 'fp_seal': seal}


def evaluate_fp(bundle, metadata):
    features, observed = transform(*signals(metadata), bundle['reference_v31'], bundle['transformation'])
    from forensic_support.v3_1_fp import classify
    evidence = classify(metadata, observed)
    seal = bundle['fp_seal']
    model = predict_anomaly(bundle, features)
    score = model['anomaly_score']
    threshold = seal['threshold']
    level = alert_level(evidence, score, threshold)
    model.update(model='V3.1-FP', threshold=threshold, outlier=score >= threshold,
                 alert=bool(decision(seal['policy'], score, threshold, evidence)), alert_level=level,
                 rule_evidence=evidence, policy=seal['policy'],
                 reference_profile={'level': observed['profile_level'], 'samples': observed['profile_families']},
                 validation_fpr=seal['validation_metrics']['fpr'])
    return features, model


def policy_notes(model):
    if not (model and 'rule_evidence' in model):
        return []
    return [(code, CATEGORIES[group], REASONS.get(code, code))
            for group, codes in model['rule_evidence']['categories'].items() for code in codes]
