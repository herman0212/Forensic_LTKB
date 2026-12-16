"""Phân tích chỉ đọc cho toàn bộ JPEG đã đăng ký trong đợt tải VISION."""

import argparse
import json
from collections import Counter, defaultdict
from datetime import datetime
from itertools import combinations
from pathlib import Path
from statistics import StatisticsError, correlation

from core.exiftool_reader import ExifToolError, executable_path, read_batch, version
from core.features import FEATURES, decision
from core.format_validator import validate_jpeg
from core.integrity import sha256_file
from core.metadata_survey import (CODE_FIELDS, FIELDS, GROUPS, embedded_count, field, group_of, missing_ratio,
                                  names_by_group, numeric, present, summarize)
from scripts.download_dataset import LOCAL_ZONE, LOG, ROOT
from scripts.validate_dataset import validate

STAGE = ROOT / 'outputs/stage2'


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + '.tmp')
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n', encoding='utf-8')
    temp.replace(path)


def analyze_batch(paths, executable, timeout, acquired_hashes=None):
    acquired_hashes = acquired_hashes or {}
    entries = {path: dict(before_sha256=None, after_sha256=None, integrity='NOT_TESTED',
                          format='NOT_TESTED', jpeg_extension=path.suffix.lower() in {'.jpg', '.jpeg'},
                          extraction='NOT_TESTED', errors=[]) for path in paths}
    accepted = []
    for path, item in entries.items():
        try:
            validate_jpeg(path)
            item['format'] = 'PASS'
        except (ValueError, OSError) as error:
            item['format'] = 'FAIL'
            item['errors'].append(str(error))
        try:
            item['before_sha256'] = sha256_file(path)
            expected = acquired_hashes.get(path)
            if expected and expected != item['before_sha256']:
                item['integrity'] = 'FAIL'
                item['errors'].append('NGHIÊM TRỌNG: SHA-256 trước đọc không khớp nhật ký thu thập')
                continue
            if item['format'] == 'PASS':
                accepted.append(path)
        except OSError as error:
            item['errors'].append(str(error))
    json_rows = {}
    try:
        json_rows = read_batch(accepted, executable, timeout)
    except ExifToolError as error:
        for path in accepted:
            entries[path]['errors'].append(str(error))
    finally:
        for path, item in entries.items():
            try:
                item['after_sha256'] = sha256_file(path)
                if item['before_sha256'] is not None and item['integrity'] != 'FAIL':
                    item['integrity'] = 'PASS' if item['before_sha256'] == item['after_sha256'] else 'FAIL'
                if item['before_sha256'] is not None and item['before_sha256'] != item['after_sha256']:
                    item['errors'].append('NGHIÊM TRỌNG: SHA-256 thay đổi trong quá trình phân tích')
            except OSError as error:
                item['errors'].append(f'Không thể tính SHA-256 sau phân tích: {error}')

    for path in accepted:
        item = entries[path]
        record = json_rows.get(path) or {}
        diagnostics = [str(value) for key, value in record.items() if key.rsplit(':', 1)[-1] == 'Error']
        warnings = [str(value) for key, value in record.items() if key.rsplit(':', 1)[-1] == 'Warning']
        if warnings:
            item['warnings'] = warnings
        if not record or field(record, 'FileType', 'File') != 'JPEG' or diagnostics:
            item['extraction'] = 'FAIL'
            item['errors'].extend(diagnostics or ['ExifTool không trả về bản ghi JPEG hợp lệ'])
        else:
            item['extraction'] = 'PASS'
        if item['extraction'] == 'PASS' and item['integrity'] == 'PASS':
            item['metadata'] = record
    return entries


def correlations(columns):
    rows = []
    for first, second in combinations(columns, 2):
        pairs = [(a, b) for a, b in zip(columns[first], columns[second]) if numeric(a) is not None and numeric(b) is not None]
        if len(pairs) < 6:
            continue
        x, y = zip(*pairs)
        try:
            coefficient = correlation(x, y, method='ranked')
        except StatisticsError:
            continue
        if abs(coefficient) >= 0.85:
            rows.append(dict(first=first, second=second, pairs=len(pairs), spearman=coefficient))
    return sorted(rows, key=lambda row: (-abs(row['spearman']), -row['pairs'], row['first'], row['second']))


def statistics(observations):
    grouped = defaultdict(list)
    for device, record in observations:
        grouped[device].append(record)
    records = [record for _, record in observations]
    counts = [names_by_group(record) for record in records]
    all_groups = sorted(set(GROUPS) | {name for count in counts for name in count})
    devices = {}
    for device, rows in sorted(grouped.items()):
        identities = Counter((field(row, 'Make'), field(row, 'Model')) for row in rows)
        devices[device] = dict(images=len(rows), identities=[dict(make=make, model=model, count=n)
                                                            for (make, model), n in identities.most_common()])
    fields = {}
    for tag, group in FIELDS.items():
        range_allowed = tag not in CODE_FIELDS
        group_hits = Counter()
        for row in records:
            group_hits.update({group_of(key) for key, value in row.items()
                               if key.endswith(':' + tag) and present(value)})
        fields[tag] = dict(group=group, **summarize([field(row, tag) for row in records], range_allowed),
                           images_with_tag_by_group=dict(sorted(group_hits.items())),
                           by_device={device: summarize([field(row, tag) for row in rows], range_allowed)
                                      for device, rows in sorted(grouped.items())})
    candidates, numeric_columns = {}, {}
    for feature in FEATURES:
        values = [feature.evaluate(row) for row in records]
        result = summarize(values, feature.kind != 'phân loại')
        candidates[feature.name] = dict(summary=result, recommendation=decision(feature, result))
        if feature.kind in {'số', 'số nguyên', 'nhị phân'} and feature.decision != 'hoãn đến Train':
            numeric_columns[feature.name] = values
    return dict(images=len(records), field_count=len(FIELDS), devices=devices,
                groups={name: dict(images_present=sum(count[name] > 0 for count in counts),
                                   tags_total=sum(count[name] for count in counts),
                                   count_per_image=summarize([count[name] for count in counts])) for name in all_groups},
                all_tag_count=summarize([sum(count.values()) for count in counts]),
                origins={
                    'embedded_or_container': summarize([embedded_count(count) for count in counts]),
                    'filesystem': summarize([sum(':System:' in key or key.startswith('System:') for key in r) for r in records]),
                    'file_header': summarize([sum(key.startswith('File:') and ':System:' not in key for key in r) for r in records]),
                    'composite': summarize([count['Composite'] for count in counts]),
                }, fields=fields, features=candidates, correlations=correlations(numeric_columns),
                missing_ratio=summarize([missing_ratio(row) for row in records]),
                missing_ratio_by_image=[missing_ratio(row) for row in records])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--exiftool')
    parser.add_argument('--batch-size', type=int, default=20)
    parser.add_argument('--timeout', type=float, default=60)
    args = parser.parse_args()
    if args.batch_size < 1 or args.timeout <= 0:
        parser.error('Kích thước lô và giới hạn thời gian phải dương')
    executable = executable_path(args.exiftool)
    tool_version = version(executable)
    downloads = json.loads(LOG.read_text(encoding='utf-8'))['records']
    links = {}
    for row in downloads:
        if row['status'] in {'downloaded', 'verified_existing'}:
            path = (ROOT / row['relative_path']).resolve()
            if not path.is_relative_to((ROOT / 'dataset/pilot').resolve()) or path in links:
                raise ValueError('Nhật ký tải có đường dẫn ngoài pilot hoặc bị trùng')
            links[path] = row
    paths = sorted(links)
    observations, integrity, manifest = [], [], []
    raw_metadata = {}
    acquired_hashes = {path: item.get('sha256') for path, item in links.items()}
    for offset in range(0, len(paths), args.batch_size):
        results = analyze_batch(paths[offset:offset + args.batch_size], executable, args.timeout, acquired_hashes)
        for path, item in results.items():
            download = links[path]
            relative = path.relative_to(ROOT).as_posix()
            image_id = path.stem
            record = item.pop('metadata', None)
            integrity.append(dict(image_id=image_id, relative_path=relative, **item))
            if record is None:
                continue
            raw_metadata[image_id] = record
            observations.append((download['device'], record))
            manifest.append(dict(image_id=image_id, parent_id=None, relative_path=relative,
                                 source='VISION', source_url=download['url'], device_id=download['device'],
                                 acquired_at=download.get('collected_at', download['checked_at']),
                                 device_make=field(record, 'Make'), device_model=field(record, 'Model'),
                                 label='original', scenario=None, modified_tags=[], split=None,
                                 original_sha256=item['before_sha256'], current_sha256=item['after_sha256'],
                                 transformation_history=[]))
    errors, duplicates = validate(manifest)
    summary = statistics(observations)
    summary.update(exiftool_version=tool_version, surveyed_at=datetime.now(LOCAL_ZONE).isoformat(),
                   registered_files=len(paths), retrieval_errors=sum(r['status'] == 'error' for r in downloads),
                   retrieval_deferred=sum(r['status'] in {'planned', 'deferred'} for r in downloads),
                   retrieval_notes=dict(Counter(r.get('error', 'chưa thực hiện') for r in downloads
                                                if r['status'] not in {'downloaded', 'verified_existing'})))
    write_json(STAGE / 'metadata_json/pilot_metadata.json', raw_metadata)
    write_json(STAGE / 'statistics/metadata_statistics.json', summary)
    write_json(ROOT / 'dataset/manifests/pilot_manifest.json', manifest)
    write_json(STAGE / 'statistics/integrity_report.json', dict(
        files_tested=len(paths), status=('FAIL' if any(r['integrity'] == 'FAIL' for r in integrity)
                                       else 'PASS' if integrity and all(r['integrity'] == 'PASS' for r in integrity)
                                       else 'NOT_TESTED'),
        counts=dict(Counter(r['integrity'] for r in integrity)), files=integrity,
        duplicate_sha256=duplicates, manifest_errors=errors))
    print(f'ExifTool {tool_version}. Đã khảo sát {len(manifest)}/{len(paths)} ảnh.')
    return int(bool(errors) or len(manifest) != len(paths))


if __name__ == '__main__':
    raise SystemExit(main())
