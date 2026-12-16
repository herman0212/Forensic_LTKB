"""Tạo báo cáo, từ điển đặc trưng và ba biểu đồ từ số liệu pilot."""

import json
import re
from collections import Counter

from core.features import FEATURES
from scripts.survey_metadata import ROOT, STAGE

CHARTS = STAGE / 'charts'
REPORTS = STAGE / 'reports'


def percent(value):
    return f'{value:.1%}' if value is not None else '—'


def write_report(path, lines):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('\n'.join(lines) + '\n', encoding='utf-8')


def feature_dictionary(stats):
    lines = ['# Từ điển đặc trưng ứng viên', '',
             f"Độ khả dụng tính trên {stats['images']} ảnh đọc thành công. Ngưỡng sàng lọc thăm dò là 50% và biến phải có hơn một giá trị quan sát. Đây là tiêu chí mô tả pilot. Các đề xuất giữ còn cần xác minh trên Train.", '',
             'Giá trị thiếu lưu `null` đối với biến số, chuỗi và quy tắc suy diễn. Biến hiện diện dùng 0 khi vắng tag. Biến đếm dùng 0 khi nhóm không có tag đọc được. Nếu cần điền khuyết, trung vị số, tỷ lệ phân loại và các tham số chỉ được ước lượng trên Train. Chuỗi phân loại có thể dùng mã hóa one-hot với nhóm chưa biết, hoặc tần suất Train với một giá trị riêng cho trường hợp chưa thấy. Tỷ lệ khả dụng của đặc trưng tần suất chỉ đo độ sẵn có của tag nguồn.', '',
             'Chọn một biểu diễn phù hợp giữa kích thước, megapixel và kích thước tệp sau khi kiểm tra tương quan. Kiểm tra trùng lặp giữa các biến đếm và biến hiện diện, các thông số phơi sáng và EV. Các mã EXIF phân loại cần được xử lý như danh mục. Tọa độ tuyệt đối và thông tin nhận dạng thiết bị chi tiết chỉ phục vụ mô tả pilot vì chúng dễ học vị trí hoặc thiết bị thay cho tính nhất quán.', '']
    previous_group = None
    for index, feature in enumerate(FEATURES):
        if feature.group != previous_group:
            lines += [f'## {feature.group}', '', '| Đặc trưng | Nguồn | Công thức | Kiểu | Có dữ liệu | Ý nghĩa điều tra | Hạn chế | Đề xuất |',
                      '|---|---|---|---|---:|---|---|---|']
            previous_group = feature.group
        measured = stats['features'][feature.name]
        lines.append(f"| `{feature.name}` | {feature.source} | {feature.formula} | {feature.kind} | "
                     f"{measured['summary']['present']}/{stats['images']} ({percent(measured['summary']['rate'])}) | "
                     f"{feature.meaning} | {feature.limitation} | {measured['recommendation']} |")
        if index == len(FEATURES) - 1 or FEATURES[index + 1].group != feature.group:
            lines.append('')
    lines += ['## Tương quan trên pilot', '',
              'Phép sàng lọc mô tả tính Spearman trên từng cặp cùng khả dụng, với ít nhất 6 ảnh và |ρ| ≥ 0,85. Bảng hiện tối đa 12 cặp. Cần kiểm tra lại trong Train vì mẫu nhỏ và tập trung theo thiết bị.', '',
              '| Cặp đặc trưng | Ảnh cùng khả dụng | Spearman ρ |', '|---|---:|---:|']
    for row in stats['correlations'][:12]:
        lines.append(f"| `{row['first']}` và `{row['second']}` | {row['pairs']} | {row['spearman']:.3f} |")
    write_report(ROOT / 'docs/feature_dictionary.md', lines)


def metadata_report(stats, integrity):
    devices = stats['devices']
    makes = {identity['make'] for device in devices.values() for identity in device['identities'] if identity['make']}
    models = {(identity['make'], identity['model']) for device in devices.values()
              for identity in device['identities'] if identity['model']}
    lines = ['# Khảo sát metadata JPEG VISION', '',
             f"ExifTool {stats['exiftool_version']}. Thời điểm khảo sát {stats['surveyed_at']}.", '',
             f"Đã đăng ký {stats['registered_files']} JPEG. Khảo sát thành công {stats['images']} ảnh, từ {len(devices)} thiết bị VISION, {len(makes)} hãng và {len(models)} cặp hãng–mẫu theo EXIF. Mục tiêu là 100 ảnh. Tỷ lệ thiếu trung vị {percent(stats['missing_ratio']['median'])} trên {stats['field_count']} trường theo danh sách cố định.", '',
             f"Trạng thái SHA-256 `{integrity['status']}`. Số mã băm có bản trùng `{len(integrity['duplicate_sha256'])}`. Xem chi tiết và cảnh báo của từng ảnh trong `integrity_report.json`.", '',
             '## Nhóm metadata', '', '| Nhóm | Ảnh có nhóm | Tổng tag có giá trị | Trung vị tag mỗi ảnh |', '|---|---:|---:|---:|']
    for name, row in stats['groups'].items():
        lines.append(f"| {name} | {row['images_present']} | {row['tags_total']} | {row['count_per_image']['median']} |")
    lines += ['', f"Trung vị tổng số tag trên mỗi ảnh là {stats['all_tag_count']['median']}. Trung vị tag nhúng là {stats['origins']['embedded_or_container']['median']}."]
    lines += ['', 'GPS là nhánh EXIF. Trong bảng nhóm, `EXIF` đếm phần ngoài GPS. Đặc trưng `exif_tag_count` bao gồm GPS. `File` gồm thông tin hệ thống tệp và các trường ExifTool đọc từ cấu trúc JPEG. `FileModifyDate` là thời gian hệ thống tệp. `EXIF:ModifyDate` là tag nhúng. `Composite` là nhóm ExifTool suy diễn. Tỷ lệ thiếu dùng tag theo đúng nhóm nguồn, ưu tiên ExifIFD trong EXIF và bỏ IFD1 của ảnh thu nhỏ. Tổng tag nhúng gồm các nhóm đọc từ dữ liệu ảnh ngoài File, System, ExifTool và Composite.', '',
              '## Từng trường theo đúng nhóm nguồn', '',
              '| Trường | Nhóm | Có | Thiếu | Tỷ lệ | Kiểu JSON | Giá trị phân biệt | Min | Trung vị | Max |',
              '|---|---|---:|---:|---:|---|---:|---:|---:|---:|']
    for name, row in stats['fields'].items():
        types = ', '.join(row['types']) or '—'
        values = [f'{row[key]:.8g}' if row[key] is not None else '—' for key in ('min', 'median', 'max')]
        lines.append(f"| {name} | {row['group']} | {row['present']} | {row['missing']} | {percent(row['rate'])} | "
                     f"{types} | {row['distinct']} | {' | '.join(values)} |")
    lines += ['', 'Các thống kê số của GPS là trên biểu diễn EXIF thô. Cần dùng tag `Ref` để áp hướng cho tọa độ, độ cao hoặc hướng ảnh. Các trường thời gian và mã phân loại giữ nguyên kiểu ExifTool trả về. JSON có thêm số ảnh hiện diện, thiếu, kiểu, độ phân biệt và miền giá trị theo từng thiết bị. Thuộc tính `images_with_tag_by_group` thống kê riêng ảnh có tag trùng tên từ các nhóm, kể cả Composite. Các giá trị GPS và metadata thô được giữ cục bộ.', '',
              '## Phân bố theo thiết bị', '', '| Mã VISION | Hãng và mẫu theo EXIF | Ảnh |', '|---|---|---:|']
    for device, data in devices.items():
        identity = ', '.join(f"{row['make'] or '—'} {row['model'] or '—'} ({row['count']})" for row in data['identities'])
        lines.append(f"| {device} | {identity} | {data['images']} |")
    lines += ['', '## Diễn giải điều tra', '',
              '- Kích thước, hướng và màu mô tả xuất ảnh. Cắt khung hoặc lưu lại hợp pháp có thể làm các trường thay đổi.',
              '- Make, Model và LensMake/LensModel giúp đối chiếu thông tin thiết bị khai báo. Cùng mẫu có thể có nhiều firmware và nhiều máy vật lý. Thông số chụp thay đổi theo ánh sáng và chế độ chụp.',
              '- OffsetTimeOriginal và OffsetTimeDigitized giúp so thời gian có múi giờ. SubSecTimeOriginal ghi thêm phần dưới giây, có thể vắng trên máy cũ. Chênh lệch thời gian cục bộ giả định cùng đồng hồ khi cả hai thiếu offset. So GPS với giờ chụp chỉ khi biết offset hợp lệ của giờ chụp.',
              '- GPSDateStamp và GPSTimeStamp mô tả thời điểm định vị UTC. Tọa độ, độ cao, hướng và sai số có thể phản ánh điều kiện thu tín hiệu. Thiếu GPS hoặc MakerNotes phù hợp với nhiều quy trình chụp và chia sẻ hợp pháp.',
              '- Software, CreatorTool và ProcessingSoftware có thể ghi firmware hoặc ứng dụng. Các trường HistoryAction, HistoryWhen, HistorySoftwareAgent và HistoryParameters mô tả thao tác, thời điểm, chương trình và tham số nếu phần mềm lưu XMP. Lịch sử có thể bị lược khi xuất lại hợp pháp.',
              '- Đếm tag và tỷ lệ thiếu giúp so độ đầy đủ. Khác biệt theo firmware, phần mềm và phiên bản ExifTool có thể gây báo động giả. Mỗi kết quả bất thường metadata cần được đối chiếu với bối cảnh thu thập và các chứng cứ khác trước khi kết luận về giả mạo.', '',
              'Danh sách đặc trưng, quy tắc tính, xử lý dữ liệu thiếu và quyết định nằm trong `docs/feature_dictionary.md`.']
    write_report(REPORTS / 'metadata_survey_report.md', lines)


def charts(stats):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib.ticker import MaxNLocator, PercentFormatter

    CHARTS.mkdir(parents=True, exist_ok=True)
    plt.rcParams.update({'font.family': 'DejaVu Sans', 'axes.spines.top': False, 'axes.spines.right': False,
                         'axes.titleweight': 'bold', 'font.size': 10})
    subtitle = f"VISION · {stats['images']} JPEG đọc thành công"

    def save(fig, name):
        fig.tight_layout()
        fig.savefig(CHARTS / name, dpi=150, facecolor='white')
        plt.close(fig)

    fig, ax = plt.subplots(figsize=(9, 12))
    fields = sorted(stats['fields'].items(), key=lambda row: (row[1]['rate'] or 0, row[0]))
    ax.barh([name for name, _ in fields], [row['rate'] or 0 for _, row in fields], color='#176865')
    ax.set(xlim=(0, 1), xlabel='Tỷ lệ ảnh có trường', title='Tỷ lệ xuất hiện từng trường metadata\n' + subtitle)
    ax.xaxis.set_major_formatter(PercentFormatter(1))
    ax.grid(axis='x', alpha=.22)
    save(fig, 'metadata_presence.png')

    fig, ax = plt.subplots(figsize=(8, 4.6))
    labels, values = [], []
    for name, device in sorted(stats['devices'].items()):
        for row in device['identities']:
            labels.append(f"{name} · {row['model'] or 'Mẫu chưa xác định'}")
            values.append(row['count'])
    ax.barh(labels[::-1], values[::-1], color='#176865')
    ax.set(xlabel='Số ảnh', title='Phân bố ảnh theo thiết bị VISION\n' + subtitle)
    ax.xaxis.set_major_locator(MaxNLocator(integer=True))
    ax.grid(axis='x', alpha=.22)
    save(fig, 'device_distribution.png')

    fig, ax = plt.subplots(figsize=(8, 4.6))
    ax.hist(stats['missing_ratio_by_image'], bins=[step / 10 for step in range(11)], color='#176865', edgecolor='white')
    ax.set(xlabel=f"Tỷ lệ thiếu trên {stats['field_count']} trường", ylabel='Số ảnh',
           title='Tỷ lệ metadata thiếu trên mỗi ảnh\n' + subtitle, xlim=(0, 1))
    ax.xaxis.set_major_formatter(PercentFormatter(1))
    ax.yaxis.set_major_locator(MaxNLocator(integer=True))
    save(fig, 'metadata_missing_ratio.png')


def stage_report(stats, integrity):
    log = STAGE / 'logs/pytest.txt'
    tests = 'NOT_RUN'
    tests_line = 'Chưa lưu kết quả pytest.'
    if log.exists():
        raw = log.read_bytes()
        body = raw.decode('utf-16' if raw.startswith((b'\xff\xfe', b'\xfe\xff')) else 'utf-8-sig')
        summary = next((line.strip(' =') for line in reversed(body.splitlines())
                        if re.fullmatch(r'=+ .* (?:in [\d.]+s) =+', line.strip())), '')
        tests = 'PASS' if re.search(r'^\d+ passed in ', summary) else 'FAIL'
        tests_line = f'Kết quả pytest thực tế `{summary}`.' if summary else 'Nhật ký pytest chưa có dòng tổng kết thành công.'
    devices = stats['devices']
    captured = stats['registered_files']
    surveyed = stats['images']
    models = {(row['make'], row['model']) for device in devices.values() for row in device['identities'] if row['model']}
    makes = {make for make, _ in models if make}
    status = ('COMPLETED' if surveyed == 100 and integrity['status'] == 'PASS' and tests == 'PASS' else
              'PARTIAL' if surveyed else 'BLOCKED')
    decision_counts = Counter(row['recommendation'] for row in stats['features'].values())
    lines = ['# Nghiệm thu Mốc A · GeoImageForensics V2', '', '```text',
             f'PILOT_STATUS: {status}', 'DATASET_SOURCE_STATUS: VERIFIED', 'EXIFTOOL_STATUS: READY',
             f"INTEGRITY_STATUS: {integrity['status']}",
             f"FEATURE_SURVEY_STATUS: {'COMPLETED' if surveyed == 100 else 'PARTIAL' if surveyed else 'BLOCKED'}",
             f'TEST_STATUS: {tests}', 'FULL_DATASET_STATUS: WAITING_FOR_APPROVAL', '```', '',
             '## Kết quả thực tế', '',
             f'- Đã tải {captured} trong 100 JPEG VISION mục tiêu. Đã khảo sát {surveyed} ảnh từ {len(devices)} mã thiết bị, {len(makes)} hãng và {len(models)} cặp hãng–mẫu theo EXIF.',
             f"- ExifTool {stats['exiftool_version']} xác nhận JPEG cho {sum(row['extraction'] == 'PASS' for row in integrity['files'])} ảnh. Đối chiếu byte trước và sau phân tích đạt {integrity['counts'].get('PASS', 0)}/{captured}. Số SHA-256 xuất hiện trùng là {len(integrity['duplicate_sha256'])}.",
             f"- Manifest có {len(integrity['manifest_errors'])} lỗi cấu trúc hoặc quan hệ. Pilot chưa chia phân vùng. Kiểm thử rò rỉ áp dụng cho bản ghi thử nghiệm pytest.",
             f"- Tỷ lệ thiếu trung vị {percent(stats['missing_ratio']['median'])} trên {stats['field_count']} trường. EXIF có trên {stats['groups']['EXIF']['images_present']} ảnh, nhóm GPS {stats['groups']['GPS']['images_present']}, MakerNotes {stats['groups']['MakerNotes']['images_present']}, XMP {stats['groups']['XMP']['images_present']}, IPTC {stats['groups']['IPTC']['images_present']}. Có {stats['features']['gps_valid']['summary']['present']} ảnh có đủ giá trị vĩ độ và kinh độ để kiểm tra miền và hướng.",
             f"- OffsetTimeOriginal có trên {stats['fields']['OffsetTimeOriginal']['present']} ảnh. Số ảnh tính được chênh lệch giờ GPS và giờ chụp dựa trên múi giờ là {stats['features']['gps_capture_diff']['summary']['present']}.",
             '- ' + tests_line, '', '## Đặc trưng và giả định', '',
             f"Đo độ phủ {len(stats['features'])} ứng viên qua sáu nhóm. Các đề xuất dùng ngưỡng thăm dò 50% và số giá trị phân biệt để sàng lọc. Quy mô pilot và phạm vi thiết bị được chọn có thể khiến một số biến thành hằng số hoặc tương quan mạnh trên mẫu. Xem từ điển để đối chiếu công thức và quyết định ở từng ứng viên.", '']
    for name, count in sorted(decision_counts.items()):
        lines.append(f'- {count} ứng viên · {name}.')
    lines += ['', '## Khả năng sử dụng và phần còn thiếu', '',
              'VISION phù hợp làm nguồn ảnh tham chiếu cho nghiên cứu metadata JPEG vì có nguồn gốc theo mã thiết bị, ảnh native riêng và có thể đọc các nhóm thiết bị, thời gian và thông số chụp. Dataset chính thức cần mở rộng độ phủ thiết bị và có tập đối chứng xử lý hợp pháp để đánh giá báo động giả. Metadata vắng mặt và bất thường cần được giải thích bằng lịch sử thu thập và đối chiếu chứng cứ.', '']
    for error, count in stats['retrieval_notes'].items():
        lines.append(f'- {count} mục tải còn thiếu · `{error}`.')
    if surveyed < 100:
        lines += ['', 'Giữ danh sách mẫu cố định để tải tiếp từ VISION khi máy chủ chấp nhận yêu cầu.']
    lines += ['', 'Kiểm tra lại độ phủ múi giờ, GPS và dấu vết phần mềm trên dataset chính thức. Dresden và FloreView được khảo sát tài liệu như nguồn dự phòng.', '',
              'Mốc B dự kiến 2.000 ảnh. Yêu cầu 60% Train trên toàn bộ ảnh và Train chỉ chứa ảnh tham chiếu sẽ dùng hết đúng 1.200 ảnh tham chiếu, làm Validation và Test thiếu nhãn `original`. Xem hai phương án phân vùng trong thiết kế và chốt cùng lúc phê duyệt Mốc B.', '',
              '## Tệp bàn giao', '',
              '- [README](../../../README.md), [báo cáo nguồn](../../../docs/dataset_source_report.md) và [thiết kế dataset](../../../docs/dataset_design.md).',
              '- [Khảo sát từng trường](metadata_survey_report.md) và [từ điển đặc trưng](../../../docs/feature_dictionary.md).',
              '- [Thống kê JSON](../statistics/metadata_statistics.json), [tính toàn vẹn](../statistics/integrity_report.json) và [manifest](../../../dataset/manifests/pilot_manifest.json).',
              '- [Tỷ lệ hiện diện](../charts/metadata_presence.png), [phân bố thiết bị](../charts/device_distribution.png) và [tỷ lệ thiếu](../charts/metadata_missing_ratio.png).',
              '- [Nhật ký tải](../logs/vision_download.json), [kiểm tra manifest](../logs/manifest_validation.txt) và [kết quả pytest](../logs/pytest.txt).',
              '- Mô-đun `core/format_validator.py`, `core/integrity.py`, `core/exiftool_reader.py`, `core/metadata_survey.py` và `core/features.py`.',
              '- Lệnh `scripts/download_dataset.py`, `scripts/survey_metadata.py`, `scripts/validate_dataset.py` và `scripts/report_pilot.py`.',
              '- `tests/test_pilot.py`, `tests/fixtures/minimal.jpg`, `pytest.ini`, `requirements.txt`, `.gitignore` và hai README ở thư mục công cụ ExifTool và tiếp nhận ảnh tự chụp.']
    write_report(REPORTS / 'stage2_report.md', lines)


def main():
    stats = json.loads((STAGE / 'statistics/metadata_statistics.json').read_text(encoding='utf-8'))
    integrity = json.loads((STAGE / 'statistics/integrity_report.json').read_text(encoding='utf-8'))
    feature_dictionary(stats)
    metadata_report(stats, integrity)
    if stats['images']:
        charts(stats)
    stage_report(stats, integrity)
    counts = Counter(row['recommendation'] for row in stats['features'].values())
    print(f'Đã lập báo cáo cho {stats["images"]} ảnh và {sum(counts.values())} đặc trưng ứng viên.')
    for recommendation, total in sorted(counts.items()):
        print(total, recommendation)


if __name__ == '__main__':
    main()
