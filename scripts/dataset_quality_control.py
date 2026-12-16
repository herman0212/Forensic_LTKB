"""Kiểm toán snapshot đã công bố, độc lập với tiến trình tải và dựng Mốc B."""

import argparse
import json
import time
from collections import Counter
from itertools import combinations
from statistics import StatisticsError, correlation
from pathlib import Path

from core.dataset_partition import audit
from core.dataset_variants import check_file
from core.exiftool_reader import ExifToolError, executable_path, version
from core.features import FEATURES
from core.integrity import sha256_file
from core.metadata_layout import LAYOUT_TAGS
from core.metadata_survey import field, numeric
from core.quality_near_duplicate import METHOD, image_phash, near_pairs, reviewed_groups
from core.stage_b_quality import safe_file, survey_social
from core.tool_artifacts import artifact_matrix, control_report
from scripts.build_stage_b import MANIFEST, STAGE, ordered_parents
from scripts.collect_vision import LEDGER, OUT, PILOT, PLAN, ROOT, SOCIAL_LEDGER, load
from scripts.report_pilot import write_report
from scripts.report_stage_b import train_study
from scripts.survey_metadata import write_json

QC = OUT / 'quality_control'
REVIEWS = QC / 'near_duplicate_reviews.json'


def snapshot():
    """Chờ khoảng trống ngắn nếu pipeline đang công bố một lô mới."""
    for _ in range(6):
        raw = MANIFEST.read_bytes()
        rows = json.loads(raw)
        metadata = load(STAGE / 'metadata_json/milestone_b_metadata.json')
        integrity = load(OUT / 'dataset_integrity_report.json')
        expected = {row['image_id']: row['current_sha256'] for row in rows}
        published = {name: value['after_sha256'] for name, value in integrity['final_checks'].items()}
        if (expected == published and set(expected) == set(metadata)
                and raw == MANIFEST.read_bytes()):
            import hashlib
            return rows, metadata, hashlib.sha256(raw).hexdigest()
        time.sleep(1)
    raise RuntimeError('Lô mới đang được công bố hoặc dữ liệu snapshot thiếu; hãy giữ manifest cũ và thử lại')


def controls_for(entries, limit, executable):
    ledger = QC / 'rewrite_control_manifest.json'
    previous = {row['parent_id']: row for row in load(ledger, [])}
    parents = ordered_parents([row for row in entries if row['label'] == 'original' and row['split'] == 'validation'],
                              'quality-rewrite-control')
    active = {row['image_id'] for row in parents}
    # Ưu tiên các bản đã xác minh để tránh tái ghi và giữ đối chứng ổn định khi thêm nguồn.
    parents.sort(key=lambda row: row['image_id'] not in previous)
    controls = []
    for row in parents[:limit]:
        try:
            result = control_report(row, executable, ROOT, previous.get(row['image_id']))
        except (ValueError, OSError, ExifToolError) as error:
            result = dict(parent_id=row['image_id'], split=row['split'], status='error', reason=str(error))
        controls.append(result)
        previous[row['image_id']] = result
        write_json(ledger, list(previous.values()))
    return controls, sorted(previous.keys() - active)


def hash_for(rows, metadata, blocked):
    ledger = QC / 'perceptual_hashes.json'
    existing = load(ledger, {})
    cache = existing.get('by_sha_orientation', {}) if existing.get('method') == METHOD else {}
    errors, hashes = [], {}
    for row in rows:
        identity = row['image_id']
        if identity in blocked:
            errors.append(dict(image_id=identity, error='SHA-256 không xác minh được'))
            continue
        orientation = field(metadata[identity], 'Orientation')
        key = f"{row['current_sha256']}@{orientation}"
        try:
            if key not in cache:
                value = image_phash(safe_file(ROOT, row['relative_path']), orientation)
                cache[key] = format(value, '016x')
            hashes[identity] = int(cache[key], 16)
        except (OSError, ValueError) as error:
            errors.append(dict(image_id=identity, error=str(error)))
    write_json(ledger, dict(method=METHOD, by_sha_orientation=cache))
    return hashes, errors


def feature_risks(entries, metadata, controls, executable):
    train = [row for row in entries if row['split'] == 'train' and row['label'] == 'original']
    study = train_study(train, metadata)
    series = {feature.name: [feature.evaluate(metadata[row['image_id']]) for row in train]
              for feature in FEATURES}
    paired = Counter()
    opportunities = Counter()
    by_id = {row['image_id']: row for row in entries}
    for control in controls:
        if control['status'] != 'verified_rewrite' or control['split'] != 'validation':
            continue
        parent = by_id[control['parent_id']]
        before = metadata[parent['image_id']]
        after, _ = check_file(safe_file(ROOT, control['relative_path']), executable, control['sha256'])
        for feature in FEATURES:
            x, y = feature.evaluate(before), feature.evaluate(after)
            if x is not None or y is not None:
                opportunities[feature.name] += 1
                paired[feature.name] += int(x != y)
    correlations = []
    for left, right in combinations(series, 2):
        valid = [(a, b) for a, b in zip(series[left], series[right]) if numeric(a) is not None and numeric(b) is not None]
        if len(valid) < 6:
            continue
        try:
            score = correlation(*zip(*valid), method='ranked')
        except StatisticsError:
            continue
        if abs(score) >= .9:
            correlations.append(dict(first=left, second=right, spearman=score, n=len(valid)))
    correlations.sort(key=lambda item: -abs(item['spearman']))
    flags = {}
    for name, row in study['features'].items():
        summary = row['summary']
        problems = []
        if not summary['present']:
            problems.append('không có giá trị trong Train')
        elif summary['distinct'] == 1:
            problems.append('hằng trên Train hiện có')
        if summary['missing']:
            problems.append('có dữ liệu thiếu')
        if paired[name]:
            problems.append('đổi khi tái ghi cùng giá trị')
        if any(name in (row['first'], row['second']) for row in correlations):
            problems.append('có tương quan |ρ| ≥ 0,90')
        if name in {'software_frequency', 'has_software', 'has_xmp_history', 'file_size', 'bytes_per_pixel',
                    'metadata_count', 'exif_tag_count', 'makernotes_tag_count', 'xmp_tag_count',
                    'iptc_tag_count', 'gps_tag_count', 'missing_metadata_ratio'}:
            problems.append('có thể phản ánh phần mềm hoặc quy trình ghi lại')
        flags[name] = dict(summary=summary, variance=row['variance'], rewrite_changed=paired[name],
                           rewrite_observable=opportunities[name], flags=problems)
    return dict(train_images=len(train), features=flags, high_correlations=correlations,
                model_excluded_internal_tags=sorted(LAYOUT_TAGS),
                review_scope='Train original features; paired rewrite-control from Validation only')


def artifact_markdown(results, controls, risks, snapshot_id):
    lines = ['# Kiểm toán dấu vết ExifTool', '', f'Snapshot manifest SHA-256 {snapshot_id}.', '',
             'So toàn bộ tag ExifTool đã công bố theo khóa gồm nhóm và số bản sao. Các thay đổi được phân loại thành trường chủ đích, biểu diễn thô của tọa độ chủ đích, tag nhúng chưa giải thích, bố trí nội bộ, cấu trúc tệp, Composite suy diễn và ngữ cảnh hệ thống. Giá trị trước và sau của từng ảnh ghi trong JSON cục bộ.', '',
             '| Phân vùng và loại | Số khóa phân biệt | Số lượt thay đổi |', '|---|---:|---:|']
    for name, counter in results['counts'].items():
        lines.append(f'| {name} | {len(counter)} | {sum(counter.values())} |')
    states = Counter(row['status'] for row in controls)
    lines += ['', '## Đối chứng tái ghi Validation', '',
              'Ghi lại giá trị EXIF hiện hữu trên bản sao. Nếu byte không đổi, thử ghi rồi phục hồi ImageDescription. Chỉ nhận bản đổi byte mà tag nhúng có ý nghĩa vẫn giữ nguyên. Đối chứng được quản lý theo parent_id và phân vùng nguồn trong sổ QC riêng, đứng ngoài manifest và chỉ tiêu 2.000 ảnh.', '',
              f"Kết quả {len(controls)} ca: {states['verified_rewrite']} đối chứng xác minh, "
              f"{states['no_byte_change']} ca không đổi byte, {states['review_semantic_change']} ca đổi tag nhúng cần rà soát, {states['error']} lỗi.", '',
              '| Tag | Ảnh thay đổi ngoài yêu cầu tại Validation | Đối chứng có thay đổi |',
              '|---|---:|---:|']
    val = Counter(results['counts'].get('validation/internal_layout', {}))
    val.update(results['counts'].get('validation/unrequested_embedded', {}))
    for key, count in val.most_common(20):
        lines.append(f"| {key} | {count} | {results['rewrite_control_tags'].get(key, 0)} |")
    lines += ['', 'ThumbnailOffset cùng các con trỏ bố trí nội bộ được loại khỏi cả giá trị trực tiếp và phép đếm tổng hợp. Offset múi giờ vẫn có ý nghĩa điều tra và được giữ. Những biến còn đổi trong bản tái ghi, hoặc phản ánh kích thước và phần mềm, cần kiểm tra khi chọn đặc trưng trên Train và Validation.', '',
              'Thay đổi ngoài yêu cầu có thể là tác dụng theo chuẩn định dạng hoặc do công cụ. Một tag cùng đổi trong bản đối chứng là dấu hiệu nhiễu, không đủ để kết luận nguyên nhân duy nhất.', '',
              '[Chi tiết mọi thay đổi](quality_control/tool_artifact_audit.json) · [Sổ đối chứng ghi lại](quality_control/rewrite_control_manifest.json) · [Sàng lọc đặc trưng](feature_quality_report.md)']
    write_report(OUT / 'tool_artifact_audit.md', lines)


def feature_markdown(data):
    lines = ['# Sàng lọc 45 đặc trưng trên Train', '',
             f"Khảo sát {data['train_images']} ảnh original Train. Kiểm tra độ nhạy với ExifTool bằng các đối chứng ghép cặp ở Validation. Final Test không tham gia lựa chọn.", '',
             '| Đặc trưng | Có | Thiếu | Phân biệt | Đối chứng đổi / đo được | Vấn đề cần xem xét |',
             '|---|---:|---:|---:|---:|---|']
    for name, item in data['features'].items():
        s = item['summary']
        lines.append(f"| {name} | {s['present']} | {s['missing']} | {s['distinct']} | "
                     f"{item['rewrite_changed']}/{item['rewrite_observable']} | {', '.join(item['flags']) or '—'} |")
    lines += ['', '## Tương quan mạnh trên Train', '',
              '| Biến 1 | Biến 2 | Spearman ρ | Số cặp khả dụng |', '|---|---|---:|---:|']
    for row in data['high_correlations']:
        lines.append(f"| {row['first']} | {row['second']} | {row['spearman']:.3f} | {row['n']} |")
    lines += ['', 'Giữ riêng các con trỏ nội bộ, pHash và trường quản lý manifest khỏi pipeline mô hình. Ứng viên hằng, thiếu nhiều giá trị, tương quan cao hoặc đổi sau tái ghi cần được đánh giá lại trước khi chọn. Các số liệu này chưa ấn định số lượng đặc trưng cuối.', '',
              '[Dữ liệu đo chi tiết](quality_control/feature_quality.json)']
    write_report(OUT / 'feature_quality_report.md', lines)


def near_markdown(report):
    lines = ['# Kiểm toán ảnh gần trùng bằng pHash', '',
             f"Đã tính pHash trên {report['hashed_images']} ảnh. Ngưỡng sàng lọc {report['threshold']} bit Hamming trên 63 hệ số DCT hữu dụng. "
             f"Có {report['primary_candidates']} cặp họ ảnh ở ngưỡng chính và {len(report['candidates'])} cặp ở khảo sát độ nhạy ≤ {report['sensitivity_threshold']}, "
             f"tương ứng {sum(row['observed_pairs'] for row in report['candidates'])} cặp tệp ở ngưỡng khảo sát.", '',
             f"Hiệu chuẩn bằng {sum(report['known_social_parent_distances'].values())} cặp native/social đã biết. Phân bố khoảng cách {report['known_social_parent_distances']}.", '',
             f"Có {len(report['confirmed_groups'])} nhóm đã xác minh và {len(report['cross_split_confirmed'])} nhóm đã xác minh rơi vào nhiều tập. "
             f"Số hàng chưa tính được pHash là {len(report['hash_errors'])}. ", '',
             'Họ ảnh được xác định theo ảnh gốc và parent_id. Chỉ kết luận cùng cảnh hoặc gần trùng khi đã xem nội dung và lưu quyết định gắn với SHA-256 của cặp. pHash chỉ sàng lọc, không xóa hoặc chuyển ảnh tự động. Các họ đã xác minh cùng một cảnh được gộp theo nhóm bắc cầu và phải ở cùng phân vùng trước khi nghiệm thu.', '',
             '| Họ nguồn A | Họ nguồn B | Phân vùng | Hamming nhỏ nhất | Số cặp tệp | Trạng thái rà soát |',
             '|---|---|---|---:|---:|---|']
    for row in report['candidates'][:30]:
        lines.append(f"| {row['parent_ids'][0]} | {row['parent_ids'][1]} | {' / '.join(row['splits'])} | "
                     f"{row['distance']} | {row['observed_pairs']} | {row['review_status']} |")
    lines += ['', '[Tất cả cặp nghi vấn và nhóm đã rà soát](quality_control/near_duplicate_audit.json) · [Sổ xác minh thủ công](quality_control/near_duplicate_reviews.json)']
    write_report(OUT / 'near_duplicate_report.md', lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--controls', type=int, default=16)
    parser.add_argument('--distance', type=int, default=6)
    args = parser.parse_args()
    if args.controls < 1 or not 0 <= args.distance <= 63:
        parser.error('Cần số bản đối chứng dương và khoảng cách từ 0 đến 63')
    rows, metadata, manifest_hash = snapshot()
    executable = executable_path()
    split = audit(rows, load(PILOT), metadata, official=True)
    _, social = survey_social([row for row in rows if row['label'] == 'original'], load(SOCIAL_LEDGER, {}))
    active_social = {row['source_url'] for row in rows if row['label'] == 'benign_processed'
                     and row['transformation_history'][0]['action'] == 'social'}
    for item in social['verified']:
        item['in_snapshot_manifest'] = item['social_url'] in active_social
    write_json(QC / 'social_reverification.json', dict(manifest_sha256=manifest_hash, **social))
    blocked = set()
    for row in rows:
        try:
            if sha256_file(safe_file(ROOT, row['relative_path'])) != row['current_sha256']:
                blocked.add(row['image_id'])
        except (ValueError, OSError):
            blocked.add(row['image_id'])
    if blocked:
        raise ValueError(f'Có {len(blocked)} tệp khác snapshot, dừng tính pHash cho lô này')
    controls, stale_controls = controls_for(rows, args.controls, executable)
    artifacts = artifact_matrix(rows, metadata, controls)
    write_json(QC / 'tool_artifact_audit.json', dict(manifest_sha256=manifest_hash, exiftool=version(executable),
                                                    controls=controls, stale_controls=stale_controls, **artifacts))
    hashes, hash_errors = hash_for(rows, metadata, blocked)
    if not REVIEWS.exists():
        write_json(REVIEWS, [])
    reviews = load(REVIEWS, [])
    confirmed, stale = reviewed_groups(rows, reviews)
    cross_split = [group for group in confirmed if len(group['splits']) > 1]
    upper = max(10, args.distance)
    candidates = near_pairs(rows, hashes, upper)
    for candidate in candidates:
        candidate['priority'] = 'primary' if candidate['distance'] <= args.distance else 'sensitivity'
    parents = {row['image_id']: row for row in rows if row['label'] == 'original'}
    family_distances = Counter()
    social_distances = Counter()
    for row in rows:
        parent = parents.get(row.get('parent_id'))
        if not parent or row['image_id'] not in hashes or parent['image_id'] not in hashes:
            continue
        delta = (hashes[row['image_id']] ^ hashes[parent['image_id']]).bit_count()
        if row['transformation_history'][0]['action'] == 'social':
            social_distances[delta] += 1
        family_distances[delta] += 1
    decided = {frozenset(zip(review['image_ids'], review['sha256'])) for review in reviews
               if review not in stale and review.get('decision') in {'same_scene', 'near_duplicate', 'different_scene'}}
    for candidate in candidates:
        candidate['review_status'] = ('reviewed' if frozenset(zip(candidate['image_ids'], candidate['sha256'])) in decided
                                      else 'pending')
    near = dict(manifest_sha256=manifest_hash, method=METHOD, threshold=args.distance,
                hashed_images=len(hashes), hash_errors=hash_errors,
                sensitivity_threshold=upper, primary_candidates=sum(r['priority'] == 'primary' for r in candidates),
                known_parent_distances=dict(sorted(family_distances.items())),
                known_social_parent_distances=dict(sorted(social_distances.items())),
                candidates=candidates, confirmed_groups=confirmed,
                cross_split_confirmed=cross_split, stale_reviews=stale)
    write_json(QC / 'near_duplicate_audit.json', near)
    risks = feature_risks(rows, metadata, controls, executable)
    write_json(QC / 'feature_quality.json', dict(manifest_sha256=manifest_hash, **risks))
    counts = Counter(row['label'] for row in rows)
    downloads = Counter(row['status'] for row in load(LEDGER, {}).values())
    write_json(QC / 'snapshot_summary.json', dict(manifest_sha256=manifest_hash, images=len(rows),
        labels=counts, split=split, download_counts=downloads, planned_additional=len(load(PLAN)['rows']),
        integrity='PASS' if not blocked else 'FAIL', near_review_pending=sum(row['review_status'] == 'pending' for row in candidates),
        cross_split_confirmed=len(cross_split), controls=Counter(row['status'] for row in controls),
        social_verified=len(social['verified']), social_excluded=len(social['excluded']),
        social_in_snapshot=len(active_social)))
    artifact_markdown(artifacts, controls, risks, manifest_hash)
    near_markdown(near)
    feature_markdown(risks)
    print(f'{len(rows)} ảnh kiểm toán, {sum(row["status"] == "verified_rewrite" for row in controls)} đối chứng, '
          f'{len(near["candidates"])} cặp họ ảnh nghi vấn, {risks["train_images"]} ảnh Train.')
    return int(bool(split['errors'] or cross_split or hash_errors or artifacts['anomalies']))


if __name__ == '__main__':
    raise SystemExit(main())

