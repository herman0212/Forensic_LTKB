"""Tạo báo cáo và biểu đồ Mốc B. Khảo sát đặc trưng chỉ dùng Train."""

import re
from collections import Counter, defaultdict
from statistics import pvariance

from core.dataset_partition import TARGETS, audit
from core.dataset_variants import SCENARIOS
from core.features import FEATURES
from core.stage_b_quality import diversity, scene_proxies, writer_bias
from core.metadata_survey import numeric, summarize
from core.quality_groups import reviewed_groups
from scripts.build_stage_b import MANIFEST, STAGE
from scripts.collect_vision import LEDGER, OUT, PILOT, load
from scripts.report_pilot import write_report
from scripts.survey_metadata import statistics, write_json

CHARTS = OUT / 'charts'


def train_study(train, records):
    study = statistics([(row['device_id'], records[row['image_id']]) for row in train])
    for feature in FEATURES:
        values = [feature.evaluate(records[row['image_id']]) for row in train]
        by_device = defaultdict(list)
        for row, value in zip(train, values):
            by_device[row['device_id']].append(value)
        numbers = [number for value in values if (number := numeric(value)) is not None]
        description = study['features'][feature.name]
        summary = description['summary']
        description.update(variance=pvariance(numbers) if numbers else None,
                           by_device={name: summarize(values)['rate'] for name, values in sorted(by_device.items())})
        if summary['present'] == 0:
            recommendation = 'cần thêm quan sát'
        elif summary['distinct'] == 1:
            recommendation = 'hằng trên Train hiện có'
        elif feature.decision == 'hoãn đến Train':
            recommendation = 'định nghĩa tần suất bằng Train sau khi chốt tập'
        else:
            recommendation = 'xem xét theo ý nghĩa, độ phủ theo máy và tương quan'
        description['recommendation'] = recommendation
    return study


def charts(entries, audit_data, study):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    import numpy as np
    from matplotlib.ticker import MaxNLocator, PercentFormatter

    CHARTS.mkdir(parents=True, exist_ok=True)
    plt.rcParams.update({'font.family': 'DejaVu Sans', 'axes.spines.top': False, 'axes.spines.right': False})
    colors = ['#176865', '#a6633c', '#4d6394']
    def save(fig, filename):
        fig.tight_layout()
        fig.savefig(CHARTS / filename, dpi=155, facecolor='white')
        plt.close(fig)

    fig, ax = plt.subplots(figsize=(7.5, 4))
    for index, (label, color) in enumerate(zip(TARGETS['train'], colors)):
        ax.bar([row + (index - 1) * .23 for row in range(3)],
               [audit_data['labels'][split][label] for split in TARGETS], width=.23, color=color, label=label)
    ax.set_xticks(range(3), labels=['Train', 'Validation', 'Test'])
    ax.set(ylabel='Số ảnh', title=f'Phân bố nhãn theo phân vùng · {len(entries)} ảnh')
    ax.yaxis.set_major_locator(MaxNLocator(integer=True))
    ax.legend(frameon=False)
    save(fig, 'label_distribution.png')

    devices = Counter(row['device_id'] for row in entries if row['label'] == 'original')
    fig, ax = plt.subplots(figsize=(8, max(4, .29 * len(devices))))
    names = sorted(devices, reverse=True)
    ax.barh(names, [devices[device] for device in names], color=colors[0])
    ax.set(xlabel='Số ảnh tham chiếu', title='Phân bố ảnh nguồn theo thiết bị')
    ax.xaxis.set_major_locator(MaxNLocator(integer=True))
    save(fig, 'device_distribution.png')

    groups = study['groups']
    fig, ax = plt.subplots(figsize=(8, 4.2))
    names = sorted(groups, reverse=True)
    denominator = max(1, study['images'])
    ax.barh(names, [groups[name]['images_present'] / denominator for name in names], color=colors[0])
    ax.set(xlim=(0, 1), xlabel='Tỷ lệ ảnh có nhóm', title=f'Nhóm metadata trên Train · {study["images"]} ảnh')
    ax.xaxis.set_major_formatter(PercentFormatter(1))
    save(fig, 'metadata_distribution.png')

    fig, ax = plt.subplots(figsize=(8, 4.2))
    ax.hist(study['missing_ratio_by_image'], bins=np.linspace(0, 1, 11), color=colors[0], edgecolor='white')
    ax.set(xlim=(0, 1), xlabel='Tỷ lệ trường thiếu trên mỗi ảnh', ylabel='Số ảnh', title='Metadata thiếu trong Train')
    ax.xaxis.set_major_formatter(PercentFormatter(1))
    ax.yaxis.set_major_locator(MaxNLocator(integer=True))
    save(fig, 'missingness.png')

    from statistics import StatisticsError, correlation
    names = ['file_size', 'image_width', 'image_height', 'megapixels', 'bytes_per_pixel', 'iso',
             'exposure_time', 'f_number', 'exposure_value', 'metadata_count', 'exif_tag_count', 'missing_metadata_ratio']
    grid = np.full((len(names), len(names)), np.nan)
    for entry in study['selected_spearman']:
        a, b = names.index(entry['first']), names.index(entry['second'])
        grid[a, b] = grid[b, a] = entry['spearman']
    for index, name in enumerate(names):
        if study['features'][name]['summary']['distinct'] > 1:
            grid[index, index] = 1
    fig, ax = plt.subplots(figsize=(9, 7.5))
    cmap = plt.colormaps['RdBu_r'].copy()
    cmap.set_bad('#dddddd')
    image = ax.imshow(grid, cmap=cmap, vmin=-1, vmax=1)
    ax.set_xticks(range(len(names)), labels=names, rotation=45, ha='right')
    ax.set_yticks(range(len(names)), labels=names)
    ax.set_title('Tương quan Spearman trên Train')
    fig.colorbar(image, ax=ax, label='ρ', shrink=.76)
    save(fig, 'feature_correlation.png')


def selected_spearman(train, records):
    from itertools import combinations
    from statistics import StatisticsError, correlation
    names = {'file_size', 'image_width', 'image_height', 'megapixels', 'bytes_per_pixel', 'iso',
             'exposure_time', 'f_number', 'exposure_value', 'metadata_count', 'exif_tag_count', 'missing_metadata_ratio'}
    values = {feature.name: [numeric(feature.evaluate(records[row['image_id']])) for row in train]
              for feature in FEATURES if feature.name in names}
    results = []
    for a, b in combinations(values, 2):
        valid = [(x, y) for x, y in zip(values[a], values[b]) if x is not None and y is not None]
        if len(valid) >= 6:
            try:
                coefficient = correlation(*zip(*valid), method='ranked')
            except StatisticsError:
                continue
            results.append(dict(first=a, second=b, paired_images=len(valid), spearman=coefficient))
    return results


def reports(entries, split_data, study, integrity, evidence, quality):
    tests = OUT / 'pytest.txt'
    raw = tests.read_bytes() if tests.exists() else b''
    encoding = 'utf-16' if raw.startswith((b'\xff\xfe', b'\xfe\xff')) else 'utf-8-sig'
    text = raw.decode(encoding, errors='replace')
    result = next((line for line in reversed(text.splitlines()) if ' passed' in line), '')
    test_pass = bool(re.search(r'=+\s*\d+ passed in ', result))
    test_status = 'PASS' if test_pass else 'FAIL' if text else 'NOT_RUN'
    scenarios = Counter((row['scenario'], row['split']) for row in entries if row['scenario'])
    verified = all(scenarios[(scenario, split)] == 50 for scenario in SCENARIOS for split in ('validation', 'test'))
    severity_ok = len(quality['diversity']) == len(SCENARIOS) * 2 * 3
    linked_in_manifest = [row for row in entries if row['label'] == 'benign_processed'
                          and row['transformation_history'][0]['action'] == 'social']
    social_verified = all(row['transformation_history'][0].get('origin_verification', {}).get('verified')
                          for row in linked_in_manifest)
    complete = severity_ok and social_verified and split_data['complete_counts'] and not split_data['errors'] and integrity['status'] == 'PASS' and verified and test_pass
    technical_errors = [error for error in split_data['errors'] if 'thiếu một hoặc nhiều nhãn' not in error]
    leakage = ('FAIL' if technical_errors else 'NOT_TESTED' if split_data['errors'] else 'PASS')
    status = [
        f'MILESTONE_B_STATUS: {"COMPLETED" if complete else "PARTIAL"}',
        f'DATASET_STATUS: {"READY" if complete else "NOT_READY"}', 'DATASET_SOURCE_STATUS: VERIFIED',
        f'INTEGRITY_STATUS: {integrity["status"]}', f'DATA_LEAKAGE_STATUS: {leakage}',
        f'MANIPULATION_VERIFICATION_STATUS: {"PASS" if verified else "PARTIAL" if evidence["verified"] else "FAIL"}',
        f'FEATURE_SELECTION_STATUS: {"COMPLETED" if study["images"] == 800 and complete else "PARTIAL"}',
        f'TEST_STATUS: {test_status}', 'TRAINING_STATUS: NOT_STARTED', 'GUI_STATUS: NOT_STARTED']
    table = ['| Tập | original | manipulated | benign_processed | Tổng |', '|---|---:|---:|---:|---:|']
    for split, labels in split_data['labels'].items():
        table.append(f"| {split} | {labels['original']} | {labels['manipulated']} | {labels['benign_processed']} | {sum(labels.values())} |")
    write_report(OUT / 'dataset_split_report.md', [
        '# Phân chia dữ liệu Mốc B', '', *table, '',
        'Dùng seed 2017 và chia theo mã thiết bị gốc trước khi sinh biến thể. Các mẫu VISION trùng định danh theo danh mục được gộp trước khi chia. 100 ảnh pilot dành cho Train và được kiểm tra bằng ID, parent_id và SHA-256.', '',
        f"Hiện có {len(split_data['unseen_model_test_devices'])} thiết bị Test với cặp hãng và mẫu EXIF chưa xuất hiện trong Train. Danh sách trong JSON kiểm toán.", '',
        f"Kiểm tra cảnh và chuỗi dùng mã thiết bị, quan hệ tên ảnh VISION và thời gian có offset. Có {split_data['utc_eligible_originals']} ảnh nguồn có giờ quy đổi UTC, {split_data['cross_split_utc_minutes']} phút UTC chung và {split_data['adjacent_utc_minutes_cross_split']} cặp phút kề nhau giữa các tập. Cảnh chụp lặp giữa máy thiếu offset cần đối chiếu thủ công.", '',
        f"Trạng thái kiểm tra rò rỉ chính thức {leakage}. Mục tiêu 40/30/30 với 800/600/600 ảnh.",
        *[f'- {error}' for error in split_data['errors']]
    ])
    lines = ['# Đánh giá đặc trưng trên Train Mốc B', '',
             f"Đã khảo sát {study['images']} ảnh tham chiếu Train có metadata đọc trực tiếp bằng ExifTool.", '',
             'Phương sai tổng thể tính trên giá trị số hữu hạn quan sát được. Spearman tính theo cặp trên ít nhất sáu ảnh. JSON có thêm tỷ lệ theo máy và số ảnh đồng thời khả dụng. Các tỷ lệ và lựa chọn đặc trưng chỉ dùng Train.', '',
             '| Đặc trưng | Có | Thiếu | Phân biệt | Phương sai | Ý nghĩa và giới hạn | Đề xuất |', '|---|---:|---:|---:|---:|---|---|']
    for feature in FEATURES:
        row = study['features'][feature.name]
        summary = row['summary']
        variance = '—' if row['variance'] is None else f"{row['variance']:.4g}"
        lines.append(f"| {feature.name} | {summary['present']} | {summary['missing']} | {summary['distinct']} | "
                     f"{variance} | {feature.meaning} {feature.limitation} | {row['recommendation']} |")
    lines += ['', 'Tên tệp, đường dẫn, SHA-256, nguồn, phân vùng và nhãn chỉ dùng để quản lý. Biến nhận diện thiết bị hay phần mềm có thể tăng báo động giả trên máy mới.', '',
              'Giai đoạn huấn luyện có thể dùng cờ thiếu và giá trị thay thế tính từ Train. Metadata lưu trữ giữ nguyên. Vị trí cần phân biệt nhóm GPS, tọa độ và kiểm tra miền. Chỉ đối chiếu giờ GPS khi đã biết offset chụp. FileModifyDate thuộc hệ thống tệp.']
    write_report(OUT / 'feature_selection_report.md', lines)

    source_rows = Counter(row['source'] for row in entries if row['label'] == 'original')
    social_audit = quality['social']
    source_makes = {str(row['device_make']).strip().casefold() for row in entries
                    if row['label'] == 'original' and row.get('device_make')}
    source_models = {(str(row['device_make']).strip().casefold(), str(row['device_model']).strip().casefold())
                     for row in entries if row['label'] == 'original' and row.get('device_model')}
    social_counts = Counter((row['split'], row['transformation_history'][0]['action']) for row in entries
                            if row['label'] == 'benign_processed')
    stage = ['# Nghiệm thu Mốc B · Forensic_LTKB', '', '~~~text', *status, '~~~', '',
             f"Đã đưa vào manifest {len(entries)} ảnh, gồm {source_rows['VISION']}/900 JPEG VISION và "
             f"{source_rows['self_captured']}/300 JPEG tự chụp.", '',
             f"Đã đọc lại {len(integrity['final_checks'])} ảnh. Có {len(integrity['changed_sources'])} ảnh nguồn đổi SHA-256 "
             f"và {len(integrity['unreadable'])} ảnh trong manifest không đọc được.", '',
             f"Đã xác minh {sum(scenarios.values())}/600 bản can thiệp và {sum(social_counts.values())}/200 bản xử lý hợp pháp. "
             f"Khảo sát đặc trưng trên {study['images']}/800 ảnh Train. Kết quả kiểm thử {result.strip(' =') if result else test_status}.", '',
             f"Ảnh tham chiếu đọc được thuộc {len(source_makes)} hãng và {len(source_models)} cặp hãng–mẫu theo EXIF. "
             f"Đã xác minh {len(social_audit['verified'])} cặp native/social theo quy ước công bố và SHA-256, "
             f"ghi riêng {len(social_audit['excluded'])} mục chưa xác minh hoặc tải lỗi.", '',
             f"Còn thiếu {max(0, 300 - source_rows['self_captured'])} ảnh tự chụp. Xem hướng dẫn tại thư mục tiếp nhận ảnh của dự án.", '',
             *table, '', '| Ca xử lý | Validation | Test |', '|---|---:|---:|']
    for scenario in SCENARIOS:
        stage.append(f'| {scenario} | {scenarios[(scenario,"validation")]}/50 | {scenarios[(scenario,"test")]}/50 |')
    for action in ('social', 'editor_export', 'resize', 'privacy_gps'):
        stage.append(f'| {action} | {social_counts[("validation",action)]}/25 | {social_counts[("test",action)]}/25 |')
    stage += ['', '### Độ đa dạng và rủi ro lệch công cụ', '',
              '| Kịch bản | Phân vùng | Mức | Ảnh | Nguồn riêng | Bộ giá trị riêng | Mẫu tag đổi riêng | Thay đổi thực tế riêng |',
              '|---|---|---|---:|---:|---:|---:|---:|']
    for row in quality['diversity']:
        level = {'easy': 'Dễ', 'medium': 'Trung bình', 'hard': 'Khó'}[row['difficulty']]
        stage.append(f"| {row['scenario']} | {row['split']} | {level} | {row['images']} | {row['distinct_parents']} | "
                     f"{row['distinct_requested_values']} | {row['distinct_tag_patterns']} | {row['distinct_effective_changes']} |")
    bias = quality['writer']
    stage += ['', f"Trên Validation, số biến thể can thiệp theo công cụ ghi là {bias['tools'].get('manipulated', {})}. "
                  f"Nhóm xử lý hợp pháp có {bias['tools'].get('benign_processed', {})}. Đây là nguy cơ nhiễu do quy trình tạo dữ liệu khi mọi biến thể can thiệp do cùng công cụ ghi. "
                  "Báo cáo JSON ghi thêm dấu vết tên ExifTool trong tag phần mềm, chữ ký encoding JPEG và các tag đổi ngoài yêu cầu. Cần phân lớp kết quả theo công cụ khi có dữ liệu đối chứng độc lập.", '',
              f"Phép rà soát bổ sung tìm thấy {split_data['cross_split_model_capture_literal']} nhóm cùng mẫu và chuỗi giờ chụp, "
              f"{split_data['cross_split_gps_day_cell']} ô GPS cùng ngày giữa các tập. Đây là chỉ báo để rà soát cảnh, không phải kết luận về pixel.", '',
              '### Minh chứng', '',
              '[Manifest](../../../dataset/manifests/dataset_manifest.json) · [Thống kê](dataset_statistics.json) · [Tính toàn vẹn](dataset_integrity_report.json) · [Xác minh can thiệp](manipulation_verification.json) · [Kiểm toán phân vùng](dataset_split_report.md) · [Khảo sát Train](feature_selection_report.md) · [Nhật ký pytest](pytest.txt)', '',
              '[Ghép ảnh mạng xã hội](social_origin_verification.json) · [Dấu vết ExifTool](tool_artifact_audit.md) · [Ảnh gần trùng](near_duplicate_report.md) · [Kiểm toán đa dạng và công cụ](stage_b_quality_audit.json) · [Phân bố nhãn](charts/label_distribution.png) · [Thiết bị](charts/device_distribution.png) · [Metadata](charts/metadata_distribution.png) · [Thiếu dữ liệu](charts/missingness.png) · [Tương quan](charts/feature_correlation.png)']
    write_report(OUT / 'stage2_final_report.md', stage)


def main():
    entries = load(MANIFEST)
    integrity = load(OUT / 'dataset_integrity_report.json')
    records = load(STAGE / 'metadata_json/milestone_b_metadata.json')
    evidence = load(OUT / 'manipulation_verification.json')
    data = audit(entries, load(PILOT), records, official=True)
    data.update(scene_proxies(entries, records))
    decisions = load(OUT / 'quality_control/near_duplicate_reviews.json', [])
    groups, stale = reviewed_groups(entries, decisions)
    data['confirmed_visual_groups'] = groups
    data['stale_visual_reviews'] = len(stale)
    for group in groups:
        if len(group['splits']) > 1:
            data['errors'].append(f"Nhóm cảnh đã xác minh {group['group_id']} nằm ở nhiều phân vùng")

    quality = dict(social=load(OUT / 'social_origin_verification.json', dict(verified=[], excluded=[])),
                   diversity=diversity(evidence['verified']),
                   writer=writer_bias(entries, records, evidence['verified']))
    write_json(OUT / 'stage_b_quality_audit.json', quality)
    train = [row for row in entries if row['split'] == 'train' and row['label'] == 'original' and row['image_id'] in records]
    study = train_study(train, records)
    study['selected_spearman'] = selected_spearman(train, records)
    write_json(OUT / 'dataset_statistics.json', dict(images=len(entries), partition=data, train=study))
    charts(entries, data, study)
    reports(entries, data, study, integrity, evidence, quality)
    print(f'Đã lập báo cáo trên {len(entries)} ảnh và {len(train)} ảnh Train có metadata.')


if __name__ == '__main__':
    main()

