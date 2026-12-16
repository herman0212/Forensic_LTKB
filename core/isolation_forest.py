"""Đặc trưng metadata, tiền xử lý Train và Isolation Forest của scikit-learn."""

import math
from collections import Counter
from pathlib import Path

import joblib
import numpy as np
import sklearn

from .exiftool import check_metadata_consistency, field, numeric, timestamp
from forensic_support.features import FEATURES

ROOT = Path(__file__).resolve().parents[1]
MODEL_ROOT = ROOT / 'models'
EXTRA = {
    'has_create_time': ('Thời gian', lambda r: int(field(r, 'CreateDate') is not None)),
    'has_modify_time': ('Thời gian', lambda r: int(field(r, 'ModifyDate') is not None)),
    'timestamp_valid': ('Thời gian', lambda r: None if field(r, 'DateTimeOriginal') is None else
                        int(timestamp(r, 'DateTimeOriginal', 'OffsetTimeOriginal') is not None)),
    'has_coordinates': ('GPS', lambda r: int(numeric(field(r, 'GPSLatitude')) is not None
                                            and numeric(field(r, 'GPSLongitude')) is not None)),
    'gps_time_available': ('GPS', lambda r: int(field(r, 'GPSDateStamp') is not None
                                               and field(r, 'GPSTimeStamp') is not None)),
    'has_creator_tool': ('Phần mềm xử lý', lambda r: int(field(r, 'CreatorTool') is not None)),
    'has_xmp': ('Phần mềm xử lý', lambda r: int(any(key.startswith('XMP:') for key in r))),
}

SEMANTIC = {
    'exposure_iso_normalized': ('exposure_value', 'EV trừ log₂(ISO/100)'),
    'capture_create_abs_log': ('capture_create_diff', 'log₁₊ trị tuyệt đối độ lệch chụp – số hóa'),
    'capture_modify_abs_log': ('capture_modify_diff', 'log₁₊ trị tuyệt đối độ lệch chụp – sửa'),
    'gps_capture_abs_log': ('gps_capture_diff', 'log₁₊ trị tuyệt đối độ lệch GPS – chụp'),
}


def extract_features(record):
    values = {feature.name: feature.evaluate(record) for feature in FEATURES}
    values.update({name: evaluate(record) for name, (_, evaluate) in EXTRA.items()})
    for name, (source, _) in SEMANTIC.items():
        number = numeric(values[source])
        if name == 'exposure_iso_normalized':
            iso = numeric(values['iso'])
            values[name] = number - math.log2(iso / 100) if number is not None and iso and iso > 0 else None
        else:
            values[name] = math.log1p(abs(number)) if number is not None else None
    return values


def category(value):
    if value is None or value == '':
        return 'Unknown'
    if isinstance(value, tuple):
        return ' / '.join(str(part) for part in value)
    if isinstance(value, (str, int, float)) and (not isinstance(value, float) or math.isfinite(value)):
        return str(value)
    return 'Unknown'


def preprocess_features(rows, preprocessor):
    matrix = []
    for row in rows:
        values = []
        for spec in preprocessor['schema']:
            value = row.get(spec['name'])
            if spec['kind'] == 'onehot':
                values.extend(float(category(value) == key) for key in spec['categories'])
            elif spec['kind'] == 'frequency':
                values.append(spec['frequency'].get(category(value), 0.0))
            else:
                number = numeric(value)
                values.append(spec['median'] if number is None else number)
                if spec['indicator']:
                    values.append(float(number is None))
        matrix.append(values)
    return np.asarray(matrix, dtype=float).reshape(len(rows), len(preprocessor['order']))


def predict_anomaly(bundle, features):
    matrix = preprocess_features([features], bundle['preprocessor'])
    estimator = bundle['estimator']
    raw = float(estimator.score_samples(matrix)[0])
    severity = -raw
    threshold = float(bundle['threshold'])
    details, flagged, missing = [], [], []
    for spec in bundle['preprocessor']['schema']:
        name = spec['name']
        value = features.get(name)
        if spec['kind'] == 'numeric':
            number = numeric(value)
            if number is None:
                missing.append(name)
            q1, q3 = spec['q1'], spec['q3']
            span = q3 - q1
            if number is not None and (number < q1 - 1.5 * span or number > q3 + 1.5 * span):
                flagged.append(f'{name} ngoài hàng rào tứ phân vị Train')
            reference = {key: spec[key] for key in ('median', 'q1', 'q3')}
        else:
            label = category(value)
            if label == 'Unknown':
                missing.append(name)
            elif label not in spec['frequency']:
                flagged.append(f'{name} có giá trị chưa gặp trên Train')
            reference = {'train_frequency': spec['frequency'].get(label, 0.0)}
        details.append(dict(name=name, value=value, reference=reference))
    return dict(outlier=severity >= threshold, anomaly_score=severity, threshold=threshold, raw_score=raw,
                decision_function=float(estimator.decision_function(matrix)[0]),
                sklearn_predict=int(estimator.predict(matrix)[0]), count=matrix.shape[1],
                differences=flagged, missing=missing, features=details, model=bundle.get('name', 'Isolation Forest'),
                train_scores=bundle['train_scores'], validation_fpr=bundle.get('validation', {}).get('fpr'),
                experimental=bundle.get('experimental', False))


def load_model(path):
    import json
    from .sha256 import sha256_file
    path = Path(path).resolve()
    if not path.is_relative_to(MODEL_ROOT.resolve()) or path.suffix != '.joblib':
        raise ValueError('Chỉ tải mô hình tin cậy trong thư mục models của dự án.')
    receipt = path.with_suffix('.json')
    expected = json.loads(receipt.read_text(encoding='utf-8'))['sha256']
    if sha256_file(path) != expected:
        raise ValueError('SHA-256 mô hình không khớp biên nhận nội bộ.')
    result = joblib.load(path)
    if result.get('sklearn') != sklearn.__version__ or 'threshold' not in result:
        raise ValueError('Mô hình không tương thích hoặc chưa hiệu chỉnh.')
    return result


# V3 separates investigation evidence from identifying variables used only for lookup.
PROFILE_VARIABLES = (
    'bytes_per_pixel', 'megapixels', 'aspect_ratio', 'iso', 'exposure_time', 'f_number', 'focal_length',
    'gps_altitude', 'capture_create_abs_log', 'capture_modify_abs_log', 'gps_capture_abs_log',
    'metadata_count', 'missing_metadata_ratio', 'has_makernotes', 'has_gps', 'exposure_iso_normalized',
)
PROFILE_CATEGORIES = ('orientation', 'white_balance', 'metering_mode', 'exposure_program', 'flash')


def _valid_number(value, minimum=0, strict=True):
    number = numeric(value)
    if number is None:
        return None
    return int(number > minimum if strict else number >= minimum)


def _precedes(delta):
    return None if delta is None else int(delta < 0)


def extract_v3_features(raw, rules=None):
    """Expose numeric relations and lookup keys without passing identifiers to the estimator."""
    features = extract_features(raw)
    if rules is None:
        rules = check_metadata_consistency(raw)
    states = {entry['code']: entry['status'] for entry in rules}
    lat = field(raw, 'GPSLatitude', 'GPS')
    lon = field(raw, 'GPSLongitude', 'GPS')
    alt = numeric(field(raw, 'GPSAltitude', 'GPS'))
    alt_ref = field(raw, 'GPSAltitudeRef', 'GPS')
    firmware = field(raw, 'Software')
    xmp_software = field(raw, 'CreatorTool', 'XMP')
    make, model = field(raw, 'Make'), field(raw, 'Model')
    orientation = numeric(features['orientation'])
    features.update(
        _make=str(make or '').strip().casefold(), _model=str(model or '').strip().casefold(),
        create_precedes_capture=_precedes(features['capture_create_diff']),
        modify_precedes_capture=_precedes(features['capture_modify_diff']),
        gps_pair_complete=int(lat is not None and lon is not None) if lat is not None or lon is not None else None,
        gps_altitude_valid=int(alt >= 0 and alt_ref in (0, 1)) if alt is not None and alt_ref is not None else None,
        gps_timestamp_valid=None if states.get('G03') not in {'valid', 'conflict'} else int(states['G03'] == 'valid'),
        iso_valid=_valid_number(features['iso']), exposure_time_valid=_valid_number(features['exposure_time']),
        aperture_valid=_valid_number(features['f_number']), focal_length_valid=_valid_number(features['focal_length']),
        orientation_valid=int(orientation in range(1, 9)) if orientation is not None else None,
        device_cross_container_conflict=None if states.get('D02') not in {'valid', 'conflict'}
        else int(states['D02'] == 'conflict'),
        software_cross_container_conflict=int(firmware.strip().casefold() != xmp_software.strip().casefold())
        if isinstance(firmware, str) and isinstance(xmp_software, str) else None,
    )
    return features


def _reference_summary(rows, unique_families):
    numeric_stats = {}
    for name in PROFILE_VARIABLES:
        observed = [number for row in rows if (number := numeric(row.get(name))) is not None]
        if not observed:
            numeric_stats[name] = dict(n=0, presence=0.0)
            continue
        q1, median, q3 = map(float, np.quantile(observed, [.25, .5, .75]))
        numeric_stats[name] = dict(n=len(observed), presence=len(observed)/len(rows), median=median, q1=q1,
                                   q3=q3, iqr=q3-q1, mad=float(np.median(np.abs(np.asarray(observed)-median))),
                                   minimum=min(observed), maximum=max(observed))
    categorical = {name: {key: count / len(rows) for key, count in
                         Counter(category(row.get(name)) for row in rows).items()} for name in PROFILE_CATEGORIES}
    return dict(n=len(rows), support=len(unique_families), numeric=numeric_stats, categorical=categorical)


def build_reference_profile(rows, families, min_support=8, train_sha256=None):
    """All rows belong to Train or to the fitting portion of a grouped fold."""
    if len(rows) != len(families) or not rows or min_support < 2:
        raise ValueError('Hồ sơ tham chiếu cần ảnh Train và họ tương ứng')
    makes, models = {}, {}
    for row, family in zip(rows, families):
        make, model = row.get('_make'), row.get('_model')
        if make:
            makes.setdefault(make, []).append((row, family))
        if make and model:
            models.setdefault((make, model), []).append((row, family))

    def supported(groups):
        return {key: _reference_summary([row for row, _ in group], {family for _, family in group})
                for key, group in groups.items() if len({family for _, family in group}) >= min_support}

    by_model = {}
    for (make, model), stat in supported(models).items():
        by_model.setdefault(make, {})[model] = stat
    return dict(version='3.0', min_support=min_support, train_sha256=train_sha256, field_min=5,
                fallback=['model', 'make', 'global'], global_profile=_reference_summary(rows, set(families)),
                makes=supported(makes), models=by_model)
