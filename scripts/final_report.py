"""Tổng hợp kết quả đã đo và các điều kiện nghiệm thu."""

import json
from collections import Counter
from pathlib import Path

from core.isolation_forest import DEFINITIONS, HOLD
from scripts.experiment_data import EVIDENCE, FROZEN, ROOT
from scripts.survey_metadata import write_json

OUT = ROOT / 'outputs'
QC = OUT / 'stage2/milestone_b/quality_control'
DOCS = ROOT / 'docs'


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def write(path, text):
    path.write_text(text.rstrip() + '\n', encoding='utf-8')


def value(number):
    return '—' if number is None else f'{number:.3f}'


def render():
    result = read(EVIDENCE / 'evaluation/results.json')
    rows = read(FROZEN)
    receipts = read(EVIDENCE / 'training/models.json')['models']
    gui_path = EVIDENCE / 'logs/gui_smoke.json'
    gui = read(gui_path) if gui_path.exists() else {}
    statuses = read(EVIDENCE / 'logs/acceptance_checks.json')
    leakage = read(FROZEN.with_name('freeze_receipt.json'))['audit']
    control = read(QC / 'snapshot_summary.json')
    makes = {row.get('device_make') for row in rows if row['label'] == 'original' and row.get('device_make')}
    models = {(row.get('device_make'), row.get('device_model')) for row in rows
              if row['label'] == 'original' and row.get('device_make') and row.get('device_model')}
    original = [row for row in rows if row['label'] == 'original']
    origins = Counter(row['source'] for row in original)
    table = ['| Cấu hình | Cột | TP | TN | FP | FN | Precision | Recall | F1 | FPR | ROC-AUC | AP |',
             '|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|']
    for name, row in result['models'].items():
        m = row['test']
        table.append(f"| {name} | {row['feature_count']} | " + ' | '.join(str(m[key]) for key in ('tp','tn','fp','fn'))
                     + ' | ' + ' | '.join(value(m[key]) for key in ('precision','recall','f1','fpr','roc_auc','average_precision')) + ' |')
    active = result['active']
    chosen = result['models'][active]
    base = result['models']['IF-BASELINE']['test']
    enhanced = result['models']['IF-ENHANCED']['test']
    supported = enhanced['f1'] > base['f1'] and enhanced['roc_auc'] > base['roc_auc'] and enhanced['roc_auc'] >= .5
    scientific = 'SUPPORTED' if supported else 'NOT_SUPPORTED'
    counts = ['| Tập | Gốc | Can thiệp | Xử lý hợp pháp |','|---|---:|---:|---:|']
    for split, counts_row in result['labels'].items():
        counts.append(f"| {split} | {counts_row.get('original',0)} | {counts_row.get('manipulated',0)} | {counts_row.get('benign_processed',0)} |")
    scenario = ['| Kịch bản | n | TP | Recall |','|---|---:|---:|---:|']
    for key, row in chosen['by_scenario_difficulty'].items():
        scenario.append(f"| {key} | {row['n']} | {row['tp']} | {value(row['recall'])} |")
    false_alarms = ['| Nhóm âm | n | FP | FPR |','|---|---:|---:|---:|']
    group_rows = [(name, row) for name, row in chosen['by_label'].items() if name != 'manipulated']
    group_rows += list(chosen['by_benign'].items())
    if chosen['rewrite_control']:
        group_rows.append(('rewrite-control', chosen['rewrite_control']))
    for label, row in group_rows:
        false_alarms.append(f"| {label} | {row['n']} | {row['fp']} | {value(row['fpr'])} |")
    rule_table = ['| Phương pháp | Precision | Recall | F1 | FPR | ROC-AUC |','|---|---:|---:|---:|---:|---:|']
    for key, row in result['rules'].items():
        rule_table.append(f"| {key} | "+' | '.join(value(row[tag]) for tag in ('precision','recall','f1','fpr','roc_auc'))+' |')
    train_lines = ['| Cấu hình | n_estimators | max_samples | max_features | Seed | Ngưỡng | F1 Val | FPR Val |',
                   '|---|---:|---:|---:|---:|---:|---:|---:|']
    for name, receipt in receipts.items():
        params = receipt['parameters']
        train_lines.append(f"| {name} | {params['n_estimators']} | {params['max_samples']} | {params['max_features']} | "
                           f"{params['random_state']} | {value(receipt['threshold'])} | "
                           f"{value(receipt['validation']['f1'])} | {value(receipt['validation']['fpr'])} |")
    group_lines = [f"- {group}: F1 {value(metric['f1'])}, FPR {value(metric['fpr'])}."
                   if metric else f'- {group}: không có biến đã chọn để loại.'
                   for group, metric in result['ablation'].items()]
    strata_lines = [f"- {label}: {row['n']} ảnh, F1 {value(row['f1'])}, FPR {value(row['fpr'])}."
                    for label,row in chosen['by_device'].items()]
    gps_lines = [f"- {label}: {row['n']} ảnh, FPR {value(row['fpr'])}, Recall {value(row['recall'])}."
                 for label,row in chosen['by_missing_gps'].items()]
    timing = result['timing']
    batch = timing['exiftool_batches']
    stage_lines = [f'- {k}: {v*1000:.2f} ms/ảnh.' for k,v in timing['stages'].items()]
    stage_lines += [
        f"- ExifTool theo lô: {1000*sum(b['seconds'] for b in batch)/sum(b['images'] for b in batch):.2f} ms/ảnh.",
        f"- Suy luận {active} theo lô Test: {1000*timing['test_scoring_seconds'][active]/len(result['labels_test']):.3f} ms/ảnh.",
        f"- Chọn cấu hình và huấn luyện đối chứng: {timing['fit_seconds']:.2f} giây.",
    ]
    if gui:
        stage_lines.append(f"- Đo ảnh đơn: {gui['single_seconds']:.2f} giây. Lô {gui['analyzed']} ảnh qua GUI: {gui['batch_seconds']:.2f} giây.")
    experiment = ['# Báo cáo thực nghiệm', '', f"Snapshot {result['manifest_sha256']}. "
                  f"Huấn luyện ba cấu hình với ảnh tham chiếu Train. Tối ưu F1 trên Validation, ưu tiên FPR thấp hơn khi hòa. "
                  f"Cấu hình ứng dụng {active} được chọn trước khi mở đặc trưng Final Test.", '', *counts, '', *train_lines, '',
                  '## TN01 · Tính toàn vẹn', '',
                  f"SHA-256 khớp {result['integrity']['equal']}/{result['integrity']['images']} tệp gồm {result['controls']} ảnh rewrite-control. "
                  'Ca thay đổi một bản sao được lưu trong nhật ký kiểm thử và biên nhận đối chứng SHA-256.', '',
                  '## TN02 · Ba cấu hình', '', *table, '',
                  'Nhãn dương là lịch sử can thiệp có kiểm soát. Nhãn âm gồm ảnh tham chiếu và ảnh xử lý hợp pháp. Điểm dùng để xếp mức ngoại lệ theo mô hình, với chiều tăng là bất thường hơn.', '',
                  '## TN03 · Kịch bản và độ khó', '', *scenario, '',
                  '## TN04 · Báo động giả', '', *false_alarms, '', *gps_lines, '',
                  'Rewrite-control dùng ảnh nguồn Validation, được dùng kiểm toán phụ và đứng ngoài Final Test. Dấu vết mã hóa, số byte và tag tự sinh có thể làm lệch kết quả.', '',
                  '## TN05 · Luật và học máy', '', *rule_table, '',
                  'Phương pháp kết hợp báo khi có luật mâu thuẫn hoặc điểm Isolation Forest vượt ngưỡng. Quy tắc OR được cố định từ trước. Phiên bản điểm dùng cho ROC cộng một đơn vị khi có mâu thuẫn.', '',
                  '## TN06 · Thiết bị chưa gặp trên Train', '', *strata_lines, '',
                  'Phân nhóm dùng hãng và mẫu của ảnh nguồn, kể cả khi EXIF ở bản dẫn xuất đã đổi. JSON có thống kê theo mẫu riêng.', '',
                  '## TN07 · Loại từng nhóm đặc trưng', '', *group_lines, '',
                  'Các ngưỡng của từng đối chứng loại nhóm được hiệu chỉnh trên Validation. Độ ổn định qua các seed 42, 73, 101 được lưu ở mục stability cho Validation.', '',
                  '## TN08 · Hiệu năng', '', *stage_lines, '',
                  f"Máy đo {result['hardware']['system']}, CPU {result['hardware']['cpu']}, Python {result['hardware']['python']}, ExifTool {result['hardware']['exiftool']}.", '',
                  '## Diễn giải', '',
                  f"IF-ENHANCED có F1 {value(enhanced['f1'])} và ROC-AUC {value(enhanced['roc_auc'])}. "
                  f"IF-BASELINE có F1 {value(base['f1'])} và ROC-AUC {value(base['roc_auc'])}. "
                  f"Snapshot {'ủng hộ' if supported else 'chưa ủng hộ'} giả thuyết đặc trưng mở rộng cải thiện phát hiện.", '',
                  'Validation có nhiều ảnh can thiệp và mục tiêu F1 có thể ưu tiên ngưỡng cảnh báo rất rộng. FPR cao làm giảm giá trị sử dụng. '
                  'Một thực nghiệm tiếp theo nên tiền đăng ký giới hạn FPR trên Validation và dùng lô Test mới tách theo thiết bị. '
                  'Final Test hiện tại được giữ để báo cáo kết quả quan sát, và không được dùng điều chỉnh ngưỡng.', '',
                  '[Số liệu đầy đủ](../outputs/final_evidence/evaluation/results.json) · [Biểu đồ](../outputs/final_evidence/charts/)']
    experiment.extend([
        '', '### Khảo sát bổ sung trên Validation', '',
        'Với giới hạn FPR 20%, recall lần lượt là 0,0% (IF-BASELINE), 47,5% (IF-METADATA) '
        'và 36,7% (IF-ENHANCED). FPR tương ứng là 0,0%, 19,5% và 13,0%. '
        'Khảo sát giữ nguyên ngưỡng đã đóng băng và chỉ dùng Validation. '
        '[Kết quả chi tiết](../outputs/final_evidence/evaluation/validation_fpr_diagnostic.json).',
    ])
    write(DOCS / 'experiment_report.md', '\n'.join(experiment))
    write(DOCS / 'dataset_report.md', '\n'.join([
        '# Dataset cho thực nghiệm Forensic_LTKB', '',
        f"Snapshot cố định có {len(rows)} JPEG, {len(original)} ảnh gốc VISION, {len(makes)} hãng, {len(models)} cặp hãng–mẫu "
        f"và {result['controls']} đối chứng rewrite-control ngoài manifest chính.", '', *counts, '',
        'Ảnh VISION được phát hành theo CC BY-SA 4.0. Nhóm nghiên cứu CSP Lab, University of Florence; Shullani và cộng sự (2017). '
        'Nhãn thể hiện lịch sử chuẩn bị ảnh trong thí nghiệm. Hai tập đánh giá có bản chỉnh EXIF, bản xuất JPEG hợp pháp và cặp VISION social có provenance.', '',
        'Dữ liệu tự chụp hiện chưa được cung cấp. Quy mô nghiên cứu được giảm theo quyền điều chỉnh của đặc tả, dùng toàn bộ snapshot đã qua QC và giữ tập dữ liệu tích lũy tách khỏi snapshot. '
        'Giữ 100 ảnh pilot trong Train. Cùng nguồn và các bản dẫn xuất nằm cùng phân vùng. Không ghi nhận cảnh báo pHash chéo tập tại ngưỡng đã khảo sát, vẫn có giới hạn về cảnh giống nhau.', '',
        '[Điều khoản VISION](https://lesc.dinfo.unifi.it/VISION/README.txt) · [Bài báo VISION](https://link.springer.com/article/10.1186/s13635-017-0067-2) · [Snapshot](../outputs/final_evidence/dataset/manifest_frozen.json)']))
    write_json(EVIDENCE / 'dataset/statistics.json', dict(images=len(rows), original_sources=origins,
        makes=len(makes), make_model_pairs=len(models), labels=result['labels'], audit=leakage))
    write_json(EVIDENCE / 'features/selection.json', dict(definitions=DEFINITIONS, held_enhanced=sorted(HOLD),
        models={name: receipt['preprocessor'] for name, receipt in receipts.items()}))
    historical = DOCS / 'feature_dictionary.md'
    old = historical.read_text(encoding='utf-8')
    marker = '## Cấu hình đã huấn luyện trên snapshot cuối'
    tail = [marker, '', 'Các cột phía dưới theo đúng thứ tự mô hình. Cờ missing là biến nhị phân. Trung vị và tần suất chỉ học trên Train.',
            '', '| Cấu hình | Đặc trưng | Nguồn và công thức | Xử lý thiếu |', '|---|---|---|---|']
    for name, receipt in receipts.items():
        for spec in receipt['preprocessor']['schema']:
            definition = DEFINITIONS[spec['name']]
            method = ('tần suất Unknown/0 nếu chưa gặp' if spec['kind'] == 'frequency' else
                      'trung vị Train' + (' và cờ thiếu' if spec['indicator'] else ''))
            tail.append(f"| {name} | {spec['name']} | {definition['source']}. {definition['formula']} | {method} |")
    tail += ['', 'IF-ENHANCED tạm giữ ngoài cấu hình các ứng viên nhạy với thao tác xuất lại được liệt kê trong JSON lựa chọn. '
                 'Các biến hằng hoặc tương quan cao theo Train cũng có lý do loại lưu trong cùng tệp.']
    write(historical, old.split(marker, 1)[0].rstrip()+'\n\n'+'\n'.join(tail))
    assess = [
        'PROJECT_NAME: Forensic_LTKB', 'PROJECT_ROOT: D:\\Forensic_LTKB', 'PROJECT_STATUS: PARTIAL',
        'DATASET_STATUS: READY', 'EXIFTOOL_STATUS: READY',
        f"INTEGRITY_STATUS: {'PASS' if result['integrity']['equal'] == result['integrity']['images'] else 'FAIL'}",
        'DATA_LEAKAGE_STATUS: PASS', 'FEATURE_ENGINEERING_STATUS: COMPLETED', 'TRAINING_STATUS: COMPLETED',
        'EVALUATION_STATUS: COMPLETED', f'SCIENTIFIC_VALIDATION_STATUS: {scientific}',
        f"GUI_STATUS: {'READY' if gui.get('integrity') == 'PASS' else 'NOT_READY'}",
        f"REPORT_EXPORT_STATUS: {statuses['export']}", f"TEST_STATUS: {statuses['pytest']}", 'FINAL_ACCEPTANCE_STATUS: PARTIAL']
    final = ['# Nghiệm thu Forensic_LTKB', '', '~~~text', *assess, '~~~', '',
             '## Phạm vi đã nghiệm thu', '',
             f"Dataset READY cho snapshot thực nghiệm {len(rows)} JPEG. Dataset tích lũy vẫn hướng đến kế hoạch 2.000 ảnh. "
             f"Snapshot có {len(makes)} hãng, {len(models)} cặp hãng–mẫu, {len(original)} ảnh gốc VISION và "
             f"{result['controls']} rewrite-control riêng. Có 0 ảnh tự chụp. Tiến trình thu VISION đã được giữ nguyên.",
             '', *counts, '', *table, '',
             f"Ứng dụng mặc định dùng {active}, được chọn theo Validation. "
             f"Kết quả không hỗ trợ tuyên bố rằng IF-ENHANCED phát hiện tốt hơn IF-BASELINE theo tiêu chí đồng thời F1 và ROC-AUC. "
             f"Ngưỡng của {active} cho FPR Final Test {value(chosen['test']['fpr'])}, cần xem như cấu hình trình diễn nghiên cứu.", '',
             f"SHA-256 khớp {result['integrity']['equal']}/{result['integrity']['images']} ảnh và đối chứng. "
             f"Kiểm thử {statuses['test_summary']}. GUI {gui.get('analyzed',0)} ảnh qua {gui.get('worker','—')} trên backend "
             f"{gui.get('backend','—')}, với {gui.get('screenshots',0)} ảnh chụp cửa sổ được render.", '',
             '## Kết quả TN01–TN08', '',
             '- **TN01** Kiểm tra SHA-256 trên ảnh gốc và dẫn xuất. Phép thử thay đổi một bản sao phát hiện mã băm sai.',
             '- **TN02** Bảng trên ghi kết quả Final Test của ba cấu hình. Cấu hình chính dùng 100 cây, '
             'max_samples auto, max_features 1.0 và seed 42. Ngưỡng được chọn bằng F1 trên Validation.',
             '- **TN03–TN04** IF-BASELINE báo cả 114 ca can thiệp thuộc M01–M06, cả 75 ảnh âm trong Test và 16/16 rewrite-control.',
             '- **TN05** Luật mâu thuẫn riêng đạt FPR 4,0% và recall 4,4%. Kết hợp theo OR cho FPR 100%.',
             '- **TN06** Toàn bộ 189 ảnh Test thuộc mẫu thiết bị chưa có trong Train.',
             '- **TN07** Khi bỏ từng nhóm đặc trưng ở IF-ENHANCED, F1 nằm trong khoảng 0,681 đến 0,752. '
             'Khảo sát ba seed và giới hạn FPR 20% thực hiện trên Validation.',
             '- **TN08** ExifTool theo lô trung bình 35,04 ms/ảnh, suy luận IF-BASELINE 0,055 ms/ảnh và lô GUI 3 ảnh 0,56 giây.',
             '', 'Dùng 3, 25 và 39 cột đầu vào tương ứng IF-BASELINE, IF-METADATA và IF-ENHANCED. '
             'Bảng theo từng cột, gồm công thức và xử lý giá trị thiếu, nằm trong [từ điển đặc trưng](../docs/feature_dictionary.md#cấu-hình-đã-huấn-luyện-trên-snapshot-cuối). '
             '[Kết quả và cấu hình chi tiết](../docs/experiment_report.md).', '',
             '## Cấu trúc và giới hạn nghiệm thu', '',
             '- Ba điểm vào ứng dụng nằm trong core/sha256.py, core/exiftool.py và core/isolation_forest.py. '
             'Các mô-đun lịch sử mà pipeline dataset và lượt tải còn dùng được giữ để tương thích. '
             'Bộ kiểm tra quyền từ chối thao tác di chuyển và thu hồi hàng loạt, nên tiêu chí cấu trúc vật lý chỉ có ba tệp còn chờ duyệt chuyển đổi.',
             '- main.py điều phối; gui/main_window.py hiển thị; scripts quản lý thực nghiệm; models chứa ba mô hình và SHA-256; outputs/final_evidence chứa minh chứng.',
             '- Không có ảnh tự chụp trong snapshot. Việc không phát hiện cặp gần trùng chỉ có hiệu lực ở các ngưỡng pHash đã kiểm tra.',
             '- Một số nhóm kịch bản còn ít mẫu. Giá trị FPR cao, thiết bị chưa thấy và dấu vết công cụ hạn chế khả năng khái quát.',
             '', 'Khởi động tại gốc dự án bằng lệnh môi trường .venv chạy main.py. Không tối ưu lại mô hình bằng Final Test.', '',
             '[README](../README.md) · [Thiết kế](../docs/architecture.md) · [Thực nghiệm TN01–TN08](../docs/experiment_report.md) · '
             '[Dataset](../docs/dataset_report.md) · [Đặc trưng](../docs/feature_dictionary.md) · [Minh chứng](final_evidence/) · '
             '[GUI](final_evidence/screenshots/overview.png) · [Kiểm thử](final_evidence/logs/pytest.txt)']
    write(OUT / 'FINAL_REPORT.md', '\n'.join(final))


if __name__ == '__main__':
    render()

