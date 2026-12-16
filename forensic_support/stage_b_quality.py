"""Kiểm toán quan hệ nguồn và nguy cơ học dấu vết công cụ trong Mốc B."""

import json
from collections import Counter, defaultdict
from pathlib import Path

from core.format_validator import validate_jpeg
from core.integrity import sha256_file
from core.metadata_survey import field, gps_valid, timestamp
from scripts.collect_vision import BASE, NATIVE, ROOT

DIFFICULTIES = ('easy', 'medium', 'hard')
SOFTWARE = ('Software', 'ProcessingSoftware', 'CreatorTool')
ENCODING_TAGS = ('EncodingProcess', 'YCbCrSubSampling', 'BitsPerSample', 'ColorComponents')


def safe_file(root, relative):
    candidate = (root / relative).resolve()
    if not candidate.is_relative_to(root.resolve()):
        raise ValueError('Đường dẫn tệp ngoài dự án')
    return candidate


def social_origin(parent, social, root=ROOT):
    """Đối chiếu tên ghép do VISION công bố và SHA-256 hai bản đã thu."""
    url = parent.get('source_url') or ''
    if not url.startswith(BASE):
        raise ValueError('Ảnh nguồn nằm ngoài kho chính thức')
    native = NATIVE.fullmatch(url[len(BASE):])
    suffix = social.get('variant')
    if native is None or suffix not in {'FBH', 'FBL', 'WA'}:
        raise ValueError('Quy ước VISION native/social không hợp lệ')
    folder, filename = native.groups()
    expected_name = filename.replace('_I_nat_', f'_I_nat{suffix}_')
    expected_url = f'{BASE}{folder}/images/nat{suffix}/{expected_name}'
    if (parent.get('source') != 'VISION' or parent.get('label') != 'original'
            or social.get('status') != 'downloaded' or social.get('url') != expected_url
            or social.get('parent_id') != parent['image_id'] or parent['image_id'] != Path(filename).stem
            or social.get('image_id') != Path(expected_name).stem or social.get('split') != parent['split']
            or parent.get('device_id') != folder[:3] or social.get('device_id') != folder[:3]):
        raise ValueError('Tên, URL, mã ảnh, mã máy hoặc phân vùng không khớp chứng cứ nguồn')
    source = safe_file(root, parent['relative_path'])
    alternate = safe_file(root, social['relative_path'])
    if alternate.name != expected_name or source == alternate:
        raise ValueError('Tên hoặc đường dẫn bản social sai')
    validate_jpeg(source)
    validate_jpeg(alternate)
    native_sha = sha256_file(source)
    social_sha = sha256_file(alternate)
    if native_sha != parent['current_sha256'] or social_sha != social.get('sha256'):
        raise ValueError('SHA-256 khác biên nhận')
    if native_sha == social_sha:
        raise ValueError('Bản social có SHA-256 giống ảnh native')
    return dict(method='official_vision_native_social_pair', native_url=url, social_url=expected_url,
                native_sha256=native_sha, social_sha256=social_sha, platform=suffix, verified=True)


def survey_social(parents, ledger, root=ROOT):
    by_id = {row['image_id']: row for row in parents}
    verified, rejected, usable = [], [], {}
    order = {'FBH': 0, 'FBL': 1, 'WA': 2}
    for row in sorted(ledger.values(), key=lambda r: (r['parent_id'], order.get(r.get('variant'), 99))):
        common = dict(image_id=row['image_id'], parent_id=row['parent_id'], url=row['url'])
        if row['status'] != 'downloaded':
            rejected.append(dict(common, status=row['status'], reason=row.get('error')))
            continue
        try:
            if row['parent_id'] not in by_id:
                raise ValueError('Không tìm thấy ảnh nguồn hợp lệ trong manifest')
            match = social_origin(by_id[row['parent_id']], row, root)
        except (OSError, ValueError, KeyError) as error:
            rejected.append(dict(common, status='unverified', reason=str(error)))
            continue
        verified.append(dict(common, **match))
        usable.setdefault(row['parent_id'], dict(row, origin_verification=match))
    return usable, dict(verified=verified, excluded=rejected)


def diversity(verified):
    buckets = defaultdict(list)
    for row in verified:
        if row.get('label') == 'manipulated':
            buckets[row['scenario'], row['split'], row['difficulty']].append(row)
    result = []
    for (scenario, split, difficulty), rows in sorted(buckets.items()):
        requests = [json.dumps(row['history'][0].get('requested'), ensure_ascii=False, sort_keys=True)
                    for row in rows]
        result.append(dict(scenario=scenario, split=split, difficulty=difficulty, images=len(rows),
                           distinct_parents=len({row['parent_id'] for row in rows}),
                           distinct_requested_values=len(set(requests)),
                           distinct_tag_patterns=len({tuple(sorted(row['modified_tags'])) for row in rows}),
                           distinct_effective_changes=len({json.dumps(row.get('changes', {}), sort_keys=True)
                                                           for row in rows})))
    return result


def writer_bias(entries, records, verified):
    """Chẩn đoán dấu vết phát sinh trên Validation, không chọn biến bằng Final Test."""
    val = [row for row in entries if row['split'] == 'validation']
    by_id = {row['image_id']: row for row in val}
    tools = defaultdict(Counter)
    counters = defaultdict(Counter)
    tag_fingerprints = defaultdict(Counter)
    for row in val:
        label = row['label']
        if row['transformation_history']:
            tools[label][row['transformation_history'][0]['tool']] += 1
        data = records.get(row['image_id'], {})
        counters[label]['images'] += 1
        if any('exiftool' in str(field(data, name)).casefold() for name in SOFTWARE):
            counters[label]['explicit_exiftool_software_tags'] += 1
        for tag in ENCODING_TAGS:
            value = field(data, tag, 'File')
            if value is not None:
                tag_fingerprints[tag][f'{label}|{value}'] += 1
    incidental = Counter()
    for row in verified:
        if row['image_id'] not in by_id or row['label'] != 'manipulated':
            continue
        requested = row['history'][0]['requested']
        if any(item[0].split(':')[-1] == 'all' for item in requested):
            continue
        targets = {item[0].split(':')[-1] for item in requested}
        incidental.update(name for name in row['modified_tags'] if name.split(':')[-1] not in targets)
    return dict(scope='validation', tools={label: dict(counts) for label, counts in tools.items()},
                counts={label: dict(counts) for label, counts in counters.items()},
                encoding_signatures={tag: dict(counts) for tag, counts in tag_fingerprints.items()},
                common_changes_outside_requested_tags=dict(incidental.most_common(20)))


def scene_proxies(entries, records):
    literal, location = defaultdict(set), defaultdict(set)
    for row in entries:
        if row['label'] != 'original':
            continue
        record = records.get(row['image_id'], {})
        moment = timestamp(record, 'DateTimeOriginal', 'OffsetTimeOriginal')
        model = tuple((row[key] or '').strip().casefold() for key in ('device_make', 'device_model'))
        if moment and any(model):
            literal[(model, moment.strftime('%Y:%m:%d %H:%M:%S'))].add(row['split'])
        day = field(record, 'GPSDateStamp')
        if day and gps_valid(record) == 1:
            lat = abs(field(record, 'GPSLatitude')) * (-1 if field(record, 'GPSLatitudeRef', 'GPS') == 'S' else 1)
            lon = abs(field(record, 'GPSLongitude')) * (-1 if field(record, 'GPSLongitudeRef', 'GPS') == 'W' else 1)
            location[(day, round(lat, 3), round(lon, 3))].add(row['split'])
    return dict(cross_split_model_capture_literal=sum(len(splits) > 1 for splits in literal.values()),
                cross_split_gps_day_cell=sum(len(splits) > 1 for splits in location.values()))

