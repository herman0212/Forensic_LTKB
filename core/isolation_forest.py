"""Đặc trưng metadata, tiền xử lý Train và Isolation Forest của scikit-learn."""

import hashlib
import math
from collections import Counter
from pathlib import Path

import joblib
import numpy as np
import sklearn
from sklearn.ensemble import IsolationForest

from .exiftool import check_metadata_consistency, field, numeric, timestamp
from .features import FEATURES

ROOT = Path(__file__).resolve().parents[1]
MODEL_ROOT = ROOT / 'models'
BASELINE = ('file_size', 'image_width', 'image_height')
DIRECT = BASELINE + ('orientation', 'color_space', 'lens_make', 'lens_model', 'focal_length', 'focal_length_35mm',
                     'iso', 'exposure_time', 'f_number', 'exposure_compensation', 'flash', 'white_balance',
                     'metering_mode', 'exposure_program', 'device_model_frequency', 'gps_altitude', 'gps_direction',
                     'gps_position_error', 'software_frequency')
# Loại trước khi nhìn Test. Hai biến kích thước tệp đã nhạy với rewrite-control.
HOLD = {'file_size', 'bytes_per_pixel', 'software_frequency', 'has_software', 'has_xmp_history',
        'metadata_count', 'exif_tag_count', 'gps_tag_count', 'xmp_tag_count', 'iptc_tag_count',
        'makernotes_tag_count'}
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
DEFINITIONS = {f.name: {'group': f.group, 'kind': f.kind, 'source': f.source, 'formula': f.formula,
                       'meaning': f.meaning, 'limitation': f.limitation} for f in FEATURES}
for name, (group, _) in EXTRA.items():
    DEFINITIONS[name] = dict(group=group, kind='nhị phân', source=name, formula='Kiểm tra hiện diện/hợp lệ',
                             meaning='Mô tả độ phủ metadata.', limitation='Thiết bị có thể không ghi tag.')
CATEGORICAL = {f.name for f in FEATURES if f.kind == 'phân loại'
               or f.name in {'device_model_frequency', 'software_frequency'}}
CONFIGS = {
    'IF-BASELINE': BASELINE,
    'IF-METADATA': DIRECT,
    'IF-ENHANCED': tuple(name for name in DEFINITIONS if name not in HOLD),
}


SEMANTIC = {
    'exposure_iso_normalized': ('exposure_value', 'EV trừ log₂(ISO/100)'),
    'capture_create_abs_log': ('capture_create_diff', 'log₁₊ trị tuyệt đối độ lệch chụp – số hóa'),
    'capture_modify_abs_log': ('capture_modify_diff', 'log₁₊ trị tuyệt đối độ lệch chụp – sửa'),
    'gps_capture_abs_log': ('gps_capture_diff', 'log₁₊ trị tuyệt đối độ lệch GPS – chụp'),
}
for name, (source, formula) in SEMANTIC.items():
    DEFINITIONS[name] = dict(DEFINITIONS[source], source=DEFINITIONS[source]['source'], formula=formula)
V2_CONFIGS = {
    'consistency': ('capture_create_abs_log', 'capture_modify_abs_log', 'gps_capture_abs_log', 'gps_valid'),
    'physical': ('exposure_iso_normalized', 'exposure_value', 'iso', 'f_number', 'exposure_compensation',
                 'exposure_time', 'gps_altitude'),
}
V2_CONFIGS['combined'] = V2_CONFIGS['consistency'] + V2_CONFIGS['physical']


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


def fit_preprocessor(rows, names, prune=False, missing_indicators=True, category_encoding='frequency'):
    """Ước lượng mọi tham số từ ảnh tham chiếu Train."""
    if len(rows) < 2:
        raise ValueError('Cần ít nhất hai JPEG tham chiếu.')
    schema, rejected, numeric_columns = [], {}, {}
    for name in names:
        raw = [row.get(name) for row in rows]
        if name in CATEGORICAL:
            observed = [category(value) for value in raw]
            if prune and len(set(observed)) <= 1:
                rejected[name] = 'hằng trên Train'
                continue
            frequency = {key: count / len(raw) for key, count in Counter(observed).items()}
            schema.append(dict(name=name, kind=category_encoding, frequency=frequency,
                               categories=sorted(frequency) if category_encoding == 'onehot' else []))
            continue
        nums = [numeric(value) for value in raw]
        found = [value for value in nums if value is not None]
        if not found:
            rejected[name] = 'không có giá trị hữu hạn trên Train'
            continue
        missing = len(found) != len(nums)
        median = float(np.median(found))
        filled = np.asarray([median if value is None else value for value in nums], dtype=float)
        if prune and not missing and np.ptp(filled) == 0:
            rejected[name] = 'hằng trên Train'
            continue
        redundant = None
        if prune and not missing and np.ptp(filled):
            for prior, column in numeric_columns.items():
                if abs(np.corrcoef(column, filled)[0, 1]) >= .98:
                    redundant = prior
                    break
        if redundant:
            rejected[name] = f'tương quan Pearson tuyệt đối ≥ 0,98 với {redundant} trên Train'
            continue
        if not missing and np.ptp(filled):
            numeric_columns[name] = filled
        q1, q3 = map(float, np.quantile(found, [.25, .75]))
        schema.append(dict(name=name, kind='numeric', median=median, q1=q1, q3=q3, indicator=missing and missing_indicators))
    if not schema:
        raise ValueError('Không đủ đặc trưng trên Train.')
    order = [column for spec in schema for column in
             ([f"{spec['name']}={key}" for key in spec['categories']] if spec['kind'] == 'onehot' else
              [spec['name'], f"{spec['name']}__missing"] if spec.get('indicator') else [spec['name']])]
    return dict(schema=schema, order=order, rejected=rejected)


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


def train_model(rows, names, random_state=42, prune=False, missing_indicators=True,
                category_encoding='frequency', **parameters):
    schema = fit_preprocessor(rows, names, prune, missing_indicators, category_encoding)
    matrix = preprocess_features(rows, schema)
    settings = dict(n_estimators=100, max_samples='auto', max_features=1.0, contamination='auto',
                    random_state=random_state, n_jobs=1)
    settings.update(parameters)
    model = IsolationForest(**settings).fit(matrix)
    return dict(estimator=model, preprocessor=schema, parameters=settings, sklearn=sklearn.__version__,
                train_scores=(-model.score_samples(matrix)).tolist())


def calculate_anomaly_score(bundle, rows):
    return -bundle['estimator'].score_samples(preprocess_features(model_features(bundle, rows), bundle['preprocessor']))


def predict_anomaly(bundle, features):
    profile = bundle.get('reference_profile')
    support = reference_for(profile, features) if profile else None
    features = apply_reference_profile(profile, features) if profile else features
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
                reference_profile=dict(level=support[0], samples=support[1]['support'],
                                       version=profile['version']) if support else None,
                experimental=bundle.get('experimental', False))


def save_model(path, bundle):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix('.writing')
    joblib.dump(bundle, temp, compress=3)
    temp.replace(path)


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
PROFILE_DEVIATIONS = {f'profile_{key}': key for key in PROFILE_VARIABLES}
V3_RELATIONS = (
    'capture_create_abs_log', 'capture_modify_abs_log', 'gps_capture_abs_log', 'create_precedes_capture',
    'modify_precedes_capture', 'timestamp_valid', 'has_timezone', 'gps_pair_complete', 'gps_valid',
    'gps_altitude_valid', 'gps_timestamp_valid', 'has_coordinates', 'exposure_iso_normalized', 'exposure_value',
    'iso_valid', 'exposure_time_valid', 'aperture_valid', 'focal_length_valid', 'orientation_valid',
    'device_cross_container_conflict', 'software_cross_container_conflict',
)
V3_RAW = ('iso', 'exposure_time', 'f_number', 'focal_length', 'gps_altitude', 'orientation', 'white_balance',
          'metering_mode', 'exposure_program', 'flash', 'aspect_ratio')
V3_PROFILES = tuple(PROFILE_DEVIATIONS)
V3_ARTIFACT_SENSITIVE = {'profile_bytes_per_pixel', 'profile_megapixels', 'profile_metadata_count',
                         'profile_missing_metadata_ratio', 'profile_has_makernotes', 'profile_has_gps'}
V3_CONFIGS = {
    'IF-BASELINE': BASELINE, 'IF-RAW': V3_RAW, 'IF-RELATION': V3_RELATIONS, 'IF-PROFILE': V3_PROFILES,
    'IF-V3': V3_RELATIONS + tuple(name for name in V3_PROFILES if name not in V3_ARTIFACT_SENSITIVE),
}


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


def reference_candidates(profile, row):
    make, model = row.get('_make'), row.get('_model')
    model_ref = profile['models'].get(make, {}).get(model)
    make_ref = profile['makes'].get(make)
    return [(level, stat) for level, stat in (('model', model_ref), ('make', make_ref),
            ('global', profile['global_profile'])) if stat is not None]


def reference_for(profile, row):
    return reference_candidates(profile, row)[0]


def reference_deviation(value, stats):
    number = numeric(value)
    if number is None or not stats.get('n'):
        return None
    median = stats['median']
    scale = max(stats['iqr'], 1.4826 * stats['mad'])
    if scale == 0:
        return 0.0 if math.isclose(number, median, rel_tol=1e-9, abs_tol=1e-12) else 1.0
    distance = abs(number - median)
    return min(12.0, math.log1p(distance / scale))


def apply_reference_profile(profile, row):
    result = dict(row)
    candidates = reference_candidates(profile, row)
    for name, source in PROFILE_DEVIATIONS.items():
        suitable = next((stat['numeric'][source] for _, stat in candidates
                         if stat['numeric'][source]['n'] >= profile['field_min']), {})
        result[name] = reference_deviation(row.get(source), suitable)
    return result


def cross_fit_profiles(rows, families, min_support=8, folds=5):
    """Hash family IDs into deterministic folds. A family never appears in its fitting rows."""
    if len(rows) != len(families) or len(set(families)) < 2:
        raise ValueError('Cross-fitting cần ít nhất hai họ độc lập')
    ordered = sorted(set(families), key=lambda family: hashlib.sha256(str(family).encode()).digest())
    assignments = {family: i % folds for i, family in enumerate(ordered)}
    transformed = [None] * len(rows)
    audit = []
    for fold in sorted(set(assignments.values())):
        fitting = [i for i, family in enumerate(families) if assignments[family] != fold]
        held = [i for i, family in enumerate(families) if assignments[family] == fold]
        profile = build_reference_profile([rows[i] for i in fitting], [families[i] for i in fitting], min_support)
        for i in held:
            transformed[i] = apply_reference_profile(profile, rows[i])
        audit.append(dict(fold=fold, fitting_families=sorted({families[i] for i in fitting}),
                          held_families=sorted({families[i] for i in held})))
    return transformed, audit


def model_features(bundle, rows):
    profile = bundle.get('reference_profile')
    return [apply_reference_profile(profile, row) for row in rows] if profile else rows
