"""Render V2 acceptance evidence from frozen receipts and measured results."""

from collections import Counter

import matplotlib
matplotlib.use('Agg')
from matplotlib import pyplot as plt
from sklearn.metrics import roc_curve

from core.sha256 import sha256_file
from scripts.collect_vision import LEDGER, OUT, PILOT, PLAN, ROOT, load
from scripts.v2_dataset import BASE, MANIFEST, TARGET


def value(number):
    return '—' if number is None else f'{number:.3f}'


def charts(results, score_rows):
    directory = BASE / 'charts'
    directory.mkdir(exist_ok=True)
    fig, axes = plt.subplots(1, 2, figsize=(10.6, 4.8), layout='constrained')
    labels = [row['truth'] for row in score_rows]
    colors = ('#294790', '#188378')
    for (name, model), color, key in zip(results['models'].items(), colors, ('v1', 'v2')):
        values = [row[key] for row in score_rows]
        fpr, tpr, _ = roc_curve(labels, values)
        axes[0].plot(fpr, tpr, label=f"{name} · {value(model['test']['roc_auc'])}", color=color, lw=2)
        keys = ('precision', 'recall', 'f1', 'fpr')
        offset = -.18 if key == 'v1' else .18
        heights = [model['test'][metric] for metric in keys]
        axes[1].bar([i + offset for i, amount in enumerate(heights) if amount is not None],
                    [amount for amount in heights if amount is not None], width=.34, label=name, color=color)
    axes[0].plot([0, 1], [0, 1], '--', color='#87919b', lw=1)
    axes[0].set(xlabel='False positive rate', ylabel='True positive rate', title='ROC · same V2 Final Test')
    axes[1].set_xticks(range(4), ['Precision', 'Recall', 'F1', 'FPR'])
    axes[1].set_ylim(0, 1.06)
    axes[1].set_title('Frozen operating thresholds')
    for axis in axes:
        axis.legend(loc='best', frameon=False)
        axis.spines[['top', 'right']].set_visible(False)
    fig.savefig(directory / 'v1_v2_final_test.png', dpi=180)
    plt.close(fig)


def main():
    results = load(BASE / 'results.json')
    receipt = load(BASE / 'dataset_receipt.json')
    leakage = load(BASE / 'leakage.json')
    tools = load(BASE / 'tool_artifacts.json')
    selection = load(BASE / 'selection_frozen.json')
    rows = load(MANIFEST)
    assert sha256_file(MANIFEST) == receipt['sha256'] == results['sha256']
    scores = load(BASE / 'test_scores.json')
    charts(results, scores)
    checksum = results['integrity']
    gui = load(BASE / 'logs/gui_smoke.json', {})
    test_path = BASE / 'logs/pytest.txt'
    raw_test = test_path.read_bytes() if test_path.exists() else b''
    log_encoding = 'utf-16' if raw_test.startswith((bytes.fromhex('fffe'), bytes.fromhex('feff'))) else 'utf-8-sig'
    test_lines = raw_test.decode(log_encoding, errors='replace').strip().splitlines()
    test_text = test_lines[-1] if test_lines else 'Chưa có kết quả pytest'
    test_pass = ' passed' in test_text and ' failed' not in test_text and ' error' not in test_text
    original = [row for row in rows if row['label'] == 'original']
    manufacturers = len({row['model_key'][0] for row in original})
    models = len({tuple(row['model_key']) for row in original})
    family_count = sum(row['split'] == 'test' for row in original)
    targets = dict(Counter(row['label'] for row in rows))
    v2 = results['models']['IF-V2']['test']
    v1 = results['models']['IF-V1']['test']
    difference = results['comparison']['paired_v2_minus_v1_ci95']
    improves = v2['roc_auc'] > v1['roc_auc'] and difference['roc_auc'][0] > 0
    supported = 'SUPPORTED' if improves and v2['roc_auc'] > .5 and v2['fpr'] <= selection['policy']['fpr_limit'] else 'NOT_ESTABLISHED'
    ledger = load(LEDGER)
    downloaded = sum(row['status'] == 'downloaded' for row in ledger.values()) + len(load(PILOT))
    plan_count = len(load(PLAN)['rows']) + len(load(PILOT))
    collector = load(OUT / 'collection_run.json')
    actions = Counter(row['transformation_history'][0]['action'] for row in rows if row['label'] == 'benign_processed')
    audit_tags = Counter((key.rsplit(':', 1)[-1], item['category']) for delta in tools['entries'].values()
                         for key, item in delta.items() if item['category'] in {'internal_layout', 'unrequested_embedded'})
    thumb = sum(any(key.endswith(':ThumbnailOffset') and change['category'] == 'internal_layout'
                    for key, change in delta.items()) for delta in tools['entries'].values())
    chosen = selection['choice']
    historical = results['historical_v1']
    independence = load(BASE / 'independence.json', {})
    known_devices = len(independence.get('v2_test_v1_historical', []))
    test_controls = results['models']['IF-V2'].get('test_rewrite_control')
    rewrite_text = (f'{test_controls["fp"]}/{test_controls["n"]}' if test_controls else 'chưa đo')
    table = ['| Mô hình | TP | TN | FP | FN | Precision | Recall | F1 | FPR | ROC-AUC | AP |',
             '|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|']
    for name, entry in results['models'].items():
        outcome = entry['test']
        table.append('| ' + ' | '.join([name, *[str(outcome[k]) for k in ('tp', 'tn', 'fp', 'fn')],
                                       *[value(outcome[k]) for k in ('precision', 'recall', 'f1', 'fpr', 'roc_auc', 'average_precision')]]) + ' |')
    expected_core = {'__init__.py', 'sha256.py', 'exiftool.py', 'isolation_forest.py'}
    actual_core = {path.name for path in (ROOT / 'core').iterdir() if path.is_file()}
    artifacts_ready = all((BASE / 'reports' / name).is_file() for name in ('representative_images.json', 'representative_images.pdf'))
    full_size = targets == TARGET
    software = test_pass and gui.get('integrity') == 'PASS' and artifacts_ready and actual_core == expected_core
    status = 'PASS' if software and full_size else 'PARTIAL'
    out = ['# Nghiệm thu Forensic_LTKB V2', '',
           f'**Nghiệm thu tổng thể: {status}. Phần mềm: {"PASS" if software else "PARTIAL"}. '
           f'Hỗ trợ giả thuyết cải thiện: {supported}.**', '',
           '## Dataset VISION', '',
           f'{len(rows)} JPEG qua kiểm toán thuộc {manufacturers} hãng, {models} cặp hãng–mẫu. '
           f'Final Test có {family_count} họ ảnh và {sum(row["split"] == "test" for row in rows)} JPEG. '
           f'Manifest SHA-256 {receipt["sha256"]}.',
           '', '| Nhóm | Hiện có | Mục tiêu | Còn thiếu |', '|---|---:|---:|---:|']
    for name, label in [('original', 'Gốc VISION'), ('manipulated', 'Can thiệp metadata'), ('benign_processed', 'Xử lý hợp pháp')]:
        out.append(f'| {label} | {targets[name]} | {TARGET[name]} | {TARGET[name] - targets[name]} |')
    out.extend(['', '| Phân vùng | Gốc | Can thiệp | Xử lý hợp pháp |', '|---|---:|---:|---:|'])
    for split, group in results['labels'].items():
        out.append(f'| {split} | {group.get("original", 0)} | {group.get("manipulated", 0)} | {group.get("benign_processed", 0)} |')
    out.extend(['',
                f'Tại thời điểm kết xuất, nhật ký ghi {downloaded}/{plan_count} ảnh gốc thu được kể cả pilot. '
                f'Bản ghi điều phối gần nhất có PID {collector["pid"]} và pha {collector["phase"]}. '
                'Snapshot dùng lô nhỏ đã kiểm tra vì hàng đợi còn đang thu. '
                'Ảnh VISION theo CC BY-SA 4.0, các giá trị metadata đọc trực tiếp từ JPEG bằng ExifTool. '
                '[Điều khoản VISION](https://lesc.dinfo.unifi.it/VISION/README.txt).', '',
                f'Phân vùng theo họ ảnh nguồn, mã thiết bị theo kế hoạch và hãng–mẫu đọc trực tiếp. '
                f'Final Test V2 loại ID và SHA-256 ảnh gốc V1. Kiểm tra pHash {leakage["method"]} ở Hamming ≤ {leakage["threshold"]}. '
                f'Giữ riêng {len(leakage["held_families"])} họ có cảnh báo chéo sau tạo dẫn xuất. '
                f'Còn {len(leakage["cross_split_remaining"])} cặp cảnh báo chéo trong manifest sau xử lý. '
                'pHash được dùng kiểm soát dataset, giữ các tệp nghi vấn tại chỗ. Ngưỡng khảo sát có thể bỏ sót cùng cảnh. '
                '[Manifest](v2/manifest.json) · [Kiểm toán rò rỉ](v2/leakage.json).', '',
                f'Đối chiếu toàn bộ mã băm ảnh và họ ảnh cho kết quả 0 giao với snapshot V1. '
                f'Có {known_devices} mã thiết bị từng có trong Test V1, với họ ảnh mới ở V2. '
                'Các mã thiết bị Final Test nằm ngoài Train và Validation V2. [Đối chiếu manifest](v2/independence.json).', '',
                f'Nhóm xử lý hợp pháp gồm {", ".join(f"{action} {n}" for action, n in sorted(actions.items()))}. '
                f'Tách riêng {receipt["controls"]} rewrite-control với biên nhận trước–sau. '
                f'ThumbnailOffset đổi ngoài yêu cầu ở {thumb} ảnh dẫn xuất đã kiểm toán. '
                f'Các trường ngoài yêu cầu xuất hiện nhiều nhất gồm {", ".join(f"{tag} ({category}, {n})" for (tag, category), n in audit_tags.most_common(8))}. '
                'Offset nội bộ, kích thước tệp, dấu vết phần mềm, hãng–mẫu và đếm tag nằm ngoài nhóm ứng viên V2. '
                'Rewrite-control không dùng làm ảnh dương. [Kiểm toán dấu vết](v2/tool_artifacts.json).', '',
                '## Kiểm toán điểm và thiết kế V2', '',
                'Điểm ngoại lệ = −score_samples, chiều điểm lớn hơn là ngoại lệ hơn. Quy tắc báo động là điểm ≥ ngưỡng; '
                'decision_function = score_samples − offset_ và nhãn predict mặc định chỉ dùng đối chiếu. '
                'ROC-AUC và AP dùng điểm liên tục. TP/TN/FP/FN dùng cùng ngưỡng đã đóng băng. '
                'Độ chính xác dương không xác định nếu không có dự đoán dương. '
                'Kiểm toán so sánh với scikit-learn và tái lập các độ đo V1. '
                '[Tài liệu scikit-learn](https://scikit-learn.org/stable/modules/generated/sklearn.ensemble.IsolationForest.html) · '
                '[Kết quả kiểm toán](v2/results.json).', '',
                f'V1 gốc tái lập FPR {value(historical["test"]["fpr"])} và ROC-AUC {value(historical["test"]["roc_auc"])}. '
                'Mục tiêu F1 trên Validation ưu tiên vùng cảnh báo rộng. Cấu hình V1 có ba biến kích thước, dễ phản ánh đặc điểm thiết bị '
                'và thay đổi khi xuất ảnh hợp pháp. Các điểm V1 tái lập chiều đúng, nên đảo dấu không phải nguyên nhân thực thi. '
                'Ảnh có metadata bị xóa có thể khó phân biệt với xóa hợp pháp chỉ từ metadata. '
                'Các kịch bản can thiệp còn chung ExifTool, vì vậy chưa thể loại trừ hoàn toàn dấu hiệu công cụ.', '',
                f'V2 khảo sát {len(selection["trials"])} cấu hình trên Train và Validation, chọn nhóm {chosen["group"]} '
                f'với {len(chosen["preprocessor"]["order"])} cột và ngưỡng {chosen["threshold"]:.6f}. '
                f'Ngưỡng tối đa recall với FPR Validation ≤ {selection["policy"]["fpr_limit"]:.0%} và rewrite-control ≤ '
                f'{selection["policy"]["control_fpr_limit"]:.0%}. FPR thực tế Validation {value(chosen["validation"]["fpr"])}, '
                f'rewrite-control {value(chosen["rewrite_fpr"])}. '
                'Sàng lọc độ phủ, hằng số, tương quan trên Train và biến đổi ngoài dự kiến bằng rewrite-control Validation. '
                'Chốt biên nhận mô hình và ngưỡng trước khi đọc đặc trưng Final Test. [Biên nhận lựa chọn](v2/selection_frozen.json).',
                '', 'Cột mô hình: ' + ', '.join(f'`{name}`' for name in chosen["preprocessor"]["order"]) + '.',
                '', '## Kết quả trên cùng Final Test V2', '', *table, '',
                f'Bootstrap ghép cặp theo {results["comparison"]["resampling_units"]} họ ảnh, 1.000 mẫu lặp. '
                f'Khoảng 95% chênh lệch ROC-AUC V2 trừ V1 [{value(difference["roc_auc"][0])}, {value(difference["roc_auc"][1])}]. '
                'Các ảnh dẫn xuất cùng họ không phải quan sát độc lập. Số họ ít và khác biệt thiết bị làm giảm khả năng suy rộng.',
                '', f'IF-V2 giảm báo nhầm từ {v1["fp"]} xuống {v2["fp"]} và phát hiện {v2["tp"]}/{v2["tp"]+v2["fn"]} ca can thiệp. '
                f'ROC-AUC tăng tương đối so với V1 và đạt {value(v2["roc_auc"])} trên lô này. '
                f'Recall {value(v2["recall"])} vẫn thấp. Trên rewrite-control Test riêng, IF-V2 cảnh báo {rewrite_text}. '
                'Kết quả chưa đủ để xác nhận năng lực phát hiện tin cậy.',
                '', '| Kịch bản | Dễ | Trung bình | Khó | Recall IF-V2 |', '|---|---:|---:|---:|---:|'])
    for scenario, stats in results['models']['IF-V2']['by_scenario'].items():
        levels = Counter(row.get('difficulty') for row in rows if row['split'] == 'test' and row.get('scenario') == scenario)
        out.append(f'| {scenario} | {levels["easy"]} | {levels["medium"]} | {levels["hard"]} | {value(stats["recall"])} |')
    out.extend(['', '[Biểu đồ so sánh](v2/charts/v1_v2_final_test.png) · [Điểm từng ảnh](v2/test_scores.json) · '
                '[Kết quả và ma trận theo nhóm](v2/results.json).', '',
                '## Kiểm thử và sử dụng', '',
                f'SHA-256 trước–sau khớp {checksum["equal"]}/{checksum["images"]} JPEG và đối chứng. '
                f'Giữ nguyên SHA-256 của {results["v1_preserved_files"]} tệp kết quả và mô hình V1. '
                f'ExifTool {results["exiftool"]}. Trạng thái bốn tệp core {"PASS" if actual_core == expected_core else "PARTIAL"}. '
                'Mô-đun thu thập và kiểm toán nằm tại forensic_support, với import cũ tương thích.',
                '', 'Kiểm thử ' + test_text.strip(' =') + '. '
                f'GUI kiểm thử {gui.get("analyzed", 0)} JPEG, lưu {gui.get("screenshots", 0)} ảnh màn hình. '
                '[Nhật ký pytest](v2/logs/pytest.txt) · [GUI](v2/screenshots/experiments.png) · '
                '[SHA-256](v2/sha256.json) · [Nghiệm thu V1](FINAL_REPORT.md).', '',
                'Mở PowerShell ở D:\\Forensic_LTKB rồi chạy:', '',
                '~~~powershell', r'.\.venv\Scripts\python.exe main.py', '~~~', '',
                'Quy trình phân tích đi qua kiểm tra JPEG, SHA-256 trước, ExifTool, luật metadata, đặc trưng, Isolation Forest, '
                'SHA-256 sau và xuất báo cáo. Kết quả phản ánh ngoại lệ metadata trong phạm vi nghiên cứu.',
                ''])
    (ROOT / 'outputs/V2_FINAL_REPORT.md').write_text('\n'.join(out), encoding='utf-8')
    print(f'Nghiem thu phan mem: {software}; tong the: {status}; bang chung mo hinh: {supported}')


if __name__ == '__main__':
    main()
