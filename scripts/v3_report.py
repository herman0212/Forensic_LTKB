"""Generate the V3 charts and acceptance report from receipts, never by rerunning a model."""

from collections import Counter

import matplotlib
matplotlib.use('Agg')
from matplotlib import pyplot as plt
import numpy as np
from sklearn.metrics import precision_recall_curve, roc_curve

from core.sha256 import sha256_file
from scripts.collect_vision import LEDGER, OUT, PILOT, PLAN, ROOT, load
from scripts.v3_dataset import BASE, MANIFEST, RECEIPT, TARGET

BLUE = '#294790'
TEAL = '#187f73'


def fmt(value):
    return '—' if value is None else f'{value:.3f}'


def save(fig, directory, name):
    directory.mkdir(parents=True, exist_ok=True)
    fig.savefig(directory / name, dpi=165)
    plt.close(fig)


def charts(results, records):
    models = results['models']
    y = np.asarray([r['label'] == 'manipulated' for r in records])
    score = {name: np.asarray([r['scores'][name] for r in records]) for name in models}
    directory = BASE / 'charts'
    scope = 'Final Test V3' if results['scope'] == 'final_test' else 'Validation V3'
    fig, axes = plt.subplots(1, 2, figsize=(11.5, 4.5), layout='constrained')
    for name, values in score.items():
        fpr, recall, _ = roc_curve(y, values)
        precision, pr_recall, _ = precision_recall_curve(y, values)
        axes[0].plot(fpr, recall, label=f"{name} ({fmt(models[name]['test']['roc_auc'])})")
        axes[1].plot(pr_recall, precision, label=f"{name} ({fmt(models[name]['test']['average_precision'])})")
    axes[0].plot([0, 1], [0, 1], ls='--', color='#84929f', lw=1)
    axes[1].axhline(y.mean(), ls='--', color='#84929f', lw=1)
    axes[0].set(title='ROC', xlabel='False positive rate', ylabel='Recall')
    axes[1].set(title='Precision–recall', xlabel='Recall', ylabel='Precision')
    for ax in axes:
        ax.legend(frameon=False, fontsize=7)
    fig.suptitle(scope)
    save(fig, directory, 'roc_pr.png')

    fig, axes = plt.subplots(1, 3, figsize=(12.5, 4.0), layout='constrained')
    for name, ax in zip(('V1', 'V2', 'IF-V3'), axes):
        m = models[name]['test']
        matrix = [[m['tn'], m['fp']], [m['fn'], m['tp']]]
        ax.imshow(matrix, cmap='Blues', vmin=0, vmax=max(max(row) for row in matrix))
        for i in range(2):
            for j in range(2):
                ax.text(j, i, matrix[i][j], ha='center', va='center', color='white'
                        if matrix[i][j] >= .65 * max(max(row) for row in matrix) else '#183750')
        ax.set(xticks=[0, 1], yticks=[0, 1], xticklabels=['Negative', 'Positive'],
               yticklabels=['Negative', 'Positive'], title=name, xlabel='Predicted', ylabel='Observed')
    fig.suptitle(scope + ' · frozen operating points')
    save(fig, directory, 'confusion_matrix.png')

    fig, axes = plt.subplots(2, 2, figsize=(12, 7), layout='constrained')
    chosen = ['V1', 'V2', 'IF-V3']
    for i, key in enumerate(('recall', 'fpr', 'balanced_accuracy', 'roc_auc')):
        axes[0, 0].bar(np.arange(3) + .19 * (i-1.5), [models[name]['test'][key] for name in chosen],
                       width=.18, label=key)
    axes[0, 0].set(xticks=range(3), xticklabels=chosen, ylim=(0, 1.04), title='Model comparison')
    axes[0, 0].legend(frameon=False, fontsize=8)
    cut = load(BASE/'training/selection_frozen.json')['analysis']['IF-V3']['policy']['cut']
    axes[0, 1].hist(score['IF-V3'][~y], bins=12, alpha=.65, label='Negative', color=BLUE)
    axes[0, 1].hist(score['IF-V3'][y], bins=12, alpha=.65, label='Positive', color=TEAL)
    axes[0, 1].axvline(cut, linestyle='--', color='#aa562c', label='Frozen threshold')
    axes[0, 1].set(title='IF-V3 score distribution', xlabel='Anomaly score', ylabel='JPEG count')
    axes[0, 1].legend(frameon=False)
    groups = models['IF-V3']['groups']
    for ax, key in ((axes[1, 0], 'scenario'), (axes[1, 1], 'difficulty')):
        ax.bar(list(groups[key]), [m['recall'] for m in groups[key].values()], color=TEAL)
        ax.set(ylim=(0, 1), title=f'Recall by {key}')
    fig.suptitle(scope)
    save(fig, directory, 'comparison_scores_subgroups.png')

    devices = groups['device']
    fig, ax = plt.subplots(figsize=(9, 4), layout='constrained')
    for i, key in enumerate(('recall', 'fpr')):
        vals = [(index + .28*i, m[key]) for index, m in enumerate(devices.values()) if m[key] is not None]
        ax.bar([x for x, value in vals], [value for x, value in vals], width=.28, label=key)
    ax.set(title=scope + ' · IF-V3 by device', xticks=np.arange(len(devices))+.14,
           xticklabels=list(devices), ylim=(0, 1.05))
    ax.legend(frameon=False)
    save(fig, directory, 'devices.png')


def diagnosed():
    source = load(BASE / 'evaluation/v2_root_cause.json')
    m = source['metrics']
    lines = ['# Chẩn đoán V2 trên Train và Validation', '',
             f"Phạm vi V2 Validation gồm {m['n']} JPEG, {source['families']} họ, tối đa "
             f"{source['max_files_in_family']} ảnh mỗi họ. Final Test V1/V2 đứng ngoài chẩn đoán.", '',
             '## Đã xác minh', '',
             f"- Dấu điểm, nhãn dương và phép tính ROC-AUC tái lập. Điểm dùng -score_samples. "
             f"Tại ngưỡng V2 {source['threshold']:.6f}, TP {m['tp']}, FN {m['fn']}, FP {m['fp']}, TN {m['tn']}. "
             f"ROC-AUC {fmt(m['roc_auc'])}, recall {fmt(m['recall'])}, FPR {fmt(m['fpr'])}.",
             f"- Toàn bộ {source['unseen_val_original']}/{source['val_originals']} ảnh gốc Validation dùng mẫu không có trong Train. "
             f"Rewrite-control bị cảnh báo {source['rewrite']['flagged']}/{source['rewrite']['n']}.",
             '- Ảnh gốc, ảnh xử lý hợp pháp và ảnh can thiệp có phân bố điểm chồng lên nhau. '
             'Bảng ghi phân vị P10, P50 và P90 theo nhãn.', '',
             '| Nhãn | n | TP | FP | FN | P10 | P50 | P90 |', '|---|---:|---:|---:|---:|---:|---:|---:|']
    for name, group in source['groups']['label'].items():
        lines.append('| ' + ' | '.join([name, *[str(group[key]) for key in ('n','tp','fp','fn')],
                                        *[fmt(v) for v in group['quantiles']]]) + ' |')
    lines += ['', '| Đối chứng Train/Validation | ROC-AUC | Recall | FPR |', '|---|---:|---:|---:|']
    for key, variant in source['alternatives'].items():
        a = variant['metrics']
        lines.append(f"| {key} | {fmt(a['roc_auc'])} | {fmt(a['recall'])} | {fmt(a['fpr'])} |")
    lines += ['', '## Giới hạn giải thích', '',
              'Khác biệt mẫu thiết bị và dấu vết ghi lại có thể góp phần tạo điểm ngoại lệ. Đối chứng quan sát chưa xác lập quan hệ nhân quả. '
              'Họ ảnh chung làm số mẫu độc lập nhỏ hơn số tệp. Hành vi hợp lý hoặc xóa metadata có thể khó phân biệt chỉ từ các giá trị còn lại.',
              '', 'JSON có độ phủ trên Train/Validation, tương quan Pearson, báo động giả theo thiết bị, điểm theo độ khó và mức thiếu metadata. '
              '[Kết quả chi tiết](evaluation/v2_root_cause.json).', '']
    (BASE / 'root_cause_analysis.md').write_text('\n'.join(lines), encoding='utf-8')


def main():
    diagnosed()
    results = load(BASE / 'evaluation/results.json')
    rec = load(RECEIPT)
    orig = [row for row in load(MANIFEST) if row['label'] == 'original']
    rows = load(MANIFEST)
    qc = load(BASE / 'dataset/qc.json')
    profile = load(BASE / 'profiles/reference_profile.json')
    chosen = load(BASE / 'training/selection_frozen.json')['analysis']['IF-V3']
    archive = load(BASE / 'preserved_sha256.json')
    rewrite = load(BASE / 'dataset/tool_artifacts.json')
    diagnostics = load(BASE / 'evaluation/diagnostics_validation.json')
    gui = load(BASE / 'logs/gui_smoke.json', {})
    raw_log = (BASE / 'logs/pytest.txt').read_bytes() if (BASE / 'logs/pytest.txt').exists() else b''
    encoding = 'utf-16' if raw_log.startswith((bytes.fromhex('fffe'), bytes.fromhex('feff'))) else 'utf-8-sig'
    logs = raw_log.decode(encoding, errors='replace').strip().splitlines()
    test = logs[-1].strip('= ') if logs else 'Chưa chạy'
    test_pass = ' passed' in test and ' failed' not in test and ' error' not in test
    v1_v2 = all(sha256_file(ROOT / name) == sha for name, sha in archive.items())
    core = {path.name for path in (ROOT / 'core').glob('*.py')} == {'__init__.py','sha256.py','exiftool.py','isolation_forest.py'}
    pdf = (BASE / 'reports/representative_images.pdf').exists() and (BASE / 'reports/representative_images.json').exists()
    gui_ok = gui.get('integrity') == 'PASS'
    integrity = results['integrity']
    valid = integrity['images'] == integrity['equal'] and not integrity['failed']
    developed = test_pass and v1_v2 and core and pdf and gui_ok and valid
    final = results['scope'] == 'final_test'
    s = results['models']['IF-V3']
    scope = 'Final Test V3' if final else 'Validation V3, kết quả thăm dò'
    counts = Counter(row['label'] for row in rows)
    statuses = {
        'SOFTWARE_STATUS': 'PASS' if developed else 'PARTIAL', 'V1_V2_PRESERVATION_STATUS': 'PASS' if v1_v2 else 'FAIL',
        'DATASET_STATUS': 'READY' if dict(counts) == TARGET and final else 'PARTIAL',
        'DATA_LEAKAGE_STATUS': 'PASS' if qc['cross_split_remaining'] == 0 else 'FAIL',
        'FINAL_TEST_V3_STATUS': 'READY' if final else 'NOT_READY', 'REFERENCE_PROFILE_STATUS': 'COMPLETED',
        'FEATURE_ENGINEERING_STATUS': 'COMPLETED', 'TRAINING_STATUS': 'COMPLETED',
        'EVALUATION_STATUS': 'COMPLETED' if final else 'PARTIAL',
        'SCIENTIFIC_VALIDATION_STATUS': 'INCONCLUSIVE', 'INTEGRITY_STATUS': 'PASS' if valid else 'FAIL',
        'CORE_ARCHITECTURE_STATUS': 'PASS' if core else 'FAIL', 'GUI_STATUS': 'READY' if gui_ok else 'NOT_READY',
        'REPORT_EXPORT_STATUS': 'PASS' if pdf else 'FAIL', 'TEST_STATUS': 'PASS' if test_pass else 'FAIL',
        'FINAL_ACCEPTANCE_STATUS': 'PARTIAL',
    }
    acquisition = len(load(PILOT)) + sum(row['status'] == 'downloaded' for row in load(LEDGER).values())
    plan = len(load(PILOT)) + len(load(PLAN)['rows'])
    run = load(OUT / 'collection_run.json')
    charts(results, load(BASE / 'evaluation/scores.json'))
    out = ['# Nghiệm thu Forensic_LTKB V3', '', '~~~text', 'PROJECT_NAME: Forensic_LTKB',
           'PROJECT_ROOT: D:\\Forensic_LTKB', *[f'{key}: {value}' for key, value in statuses.items()],
           '~~~', '', '## Dataset và tính độc lập', '',
           f"{len(rows)} JPEG trong manifest, {len(orig)} ảnh nguồn, {sum(rec['families'].values())} họ theo kiểm toán, "
           f"{len({row['model_key'][0] for row in orig})} hãng và {len({tuple(row['model_key']) for row in orig})} cặp hãng–mẫu. "
           f"Rewrite-control tách riêng {len(rewrite['controls'])} ảnh.", '',
           '| Tập | Gốc | Can thiệp | Xử lý hợp pháp | Họ ảnh |','|---|---:|---:|---:|---:|']
    for split, current in rec['labels'].items():
        out.append(f"| {split} | {current.get('original',0)} | {current.get('manipulated',0)} | "
                   f"{current.get('benign_processed',0)} | {rec['families'][split]} |")
    out.extend(['', f"Quy mô mục tiêu 2.000 JPEG. Snapshot hiện thiếu {TARGET['original']-counts['original']} ảnh gốc, "
                f"{TARGET['manipulated']-counts['manipulated']} ca can thiệp và {TARGET['benign_processed']-counts['benign_processed']} ảnh xử lý hợp pháp. "
                f"Nhật ký tải ghi {acquisition}/{plan} ảnh gốc kể cả pilot. Pha gần nhất {run['phase']}, PID {run['pid']}. "
                'Metadata đọc trực tiếp từ JPEG. [VISION và giấy phép](https://lesc.dinfo.unifi.it/VISION/README.txt) · '
                '[Công bố VISION](https://link.springer.com/article/10.1186/s13635-017-0067-2).', '',
                f"Quy tắc chốt trước yêu cầu ít nhất {qc['min_test_families']} họ mới từ {qc['min_test_devices']} thiết bị. "
                f"Đợt lập snapshot tìm được {qc['reserved_families']} họ đủ điều kiện từ {qc['reserved_devices']} thiết bị. "
                'Các họ dự trữ chưa đưa vào huấn luyện hoặc tính điểm. Số dòng Test thể hiện trong bảng.', '',
                f"Kiểm soát SHA-256, parent_id, nhóm thiết bị, pHash Hamming ≤ {qc['threshold']}, ảnh chụp liên tiếp bằng số thứ tự và thời gian EXIF, "
                'và cặp native/social bằng quy tắc chính thức kèm SHA-256. Cách này vẫn có thể bỏ sót cùng cảnh khác góc hoặc mất thời điểm EXIF. '
                f"Còn {qc['cross_split_remaining']} cảnh báo pHash chéo tập trong manifest. "
                '[Manifest](v3/dataset/manifest.json) · [Biên nhận](v3/dataset/receipt.json) · [Kiểm toán](v3/dataset/qc.json).',
                '', '## Hồ sơ và cấu hình', '',
                f"Hồ sơ có một toàn cục, {len(profile['makes'])} theo hãng và {sum(map(len, profile['models'].values()))} theo mẫu. "
                f"Ngưỡng hỗ trợ {profile['min_support']} họ độc lập. Giá trị tham chiếu lấy từ Train, với cross-fitting năm phần theo họ. "
                'Tên hãng và mẫu được dùng để tìm hồ sơ, còn ma trận chứa các quan hệ và độ sai lệch. '
                '[Hồ sơ và fallback](../docs/reference_profile.md) · [Tệp hồ sơ](v3/profiles/reference_profile.json).', '',
                f"IF-V3 có {len(chosen['columns'])} cột. {chosen['setting'][0]} cây, max_samples {chosen['setting'][1]}, "
                f"max_features {chosen['setting'][2]}, seed 42. Ngưỡng đã chốt {chosen['policy']['cut']:.6f}. "
                'Chọn theo ROC-AUC và điểm vận hành có cân bằng recall/FPR trên Validation. So sánh các mức FPR 5%, 10%, 20%. '
                '[Biên nhận huấn luyện](v3/training/selection_frozen.json).', '',
                'Cột sử dụng gồm ' + ', '.join(f'`{key}`' for key in chosen['columns']) + '.',
                '', f'## So sánh trên {scope}', '',
                'Khi phạm vi là Validation, cùng dữ liệu được dùng chọn V3 và mô tả kết quả. V1/V2 dùng mô hình và ngưỡng đã lưu. '
                'Một số họ Validation từng thuộc tập phát triển trước đó.', '',
                '| Cấu hình | TP/TN/FP/FN | Precision | Recall | F1 | Accuracy | BA | Specificity | FPR | FNR | ROC-AUC | AP |',
                '|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|'])
    for name, entry in results['models'].items():
        m = entry['test']
        out.append('| ' + ' | '.join([name, '/'.join(str(m[k]) for k in ('tp','tn','fp','fn')),
                    *[fmt(m[k]) for k in ('precision','recall','f1','accuracy','balanced_accuracy','specificity','fpr','fnr',
                                         'roc_auc','average_precision')]])+' |')
    out.extend(['', f"Khoảng bootstrap ghép cặp theo {results['paired']['families']} họ và "
                f"{results['paired']['repeats']} lần lặp được lưu ở JSON. Với Validation đã dùng chọn cấu hình, "
                'khoảng này chỉ mô tả độ nhạy theo họ. [ROC/PR](v3/charts/roc_pr.png) · '
                '[Ma trận](v3/charts/confusion_matrix.png) · [Điểm và nhóm](v3/evaluation/results.json).',
                '', '## Kịch bản, độ khó, bản chất và báo động giả', '',
                '| Nhóm | Số JPEG |   TP | FP | Recall | FPR |', '|---|---:|---:|---:|---:|---:|'])
    for dimension in ('scenario','difficulty','nature','class','gps'):
        for label, m in s['groups'][dimension].items():
            out.append(f"| {dimension} / {label} | {m['n']} | {m['tp']} | {m['fp']} | {fmt(m['recall'])} | {fmt(m['fpr'])} |")
    n = s['explicit_vs_plausible']
    controls = s['rewrite_control']
    rules = s['comparison']['rules']
    combined = s['comparison']['union']
    deltas = Counter((key.rsplit(':',1)[-1], info['category']) for entry in rewrite['deltas'].values()
                     for key, info in entry.items() if info['category'] in {'unrequested_embedded','internal_layout'})
    out += ['', f"Đối chứng ExifTool bị cảnh báo {controls.get('fp',0)}/{controls['n']}. "
            f"ThumbnailOffset xuất hiện {deltas['ThumbnailOffset','internal_layout']} lần trong các thay đổi nội bộ. "
            'Các khóa layout không vào ma trận. Nhãn bản chất được chốt theo đối chiếu nguồn và thao tác đã xác minh, '
            'nằm riêng với nhãn lịch sử xử lý. [Kiểm toán ExifTool](v3/dataset/tool_artifacts.json).', '',
            f"Phân biệt mâu thuẫn xác minh và thay đổi hợp lý trong tập manipulated "
            f"{'có ROC-AUC '+fmt(n['roc_auc'])+' trên '+str(n['n'])+' JPEG' if n else 'chưa đủ hai nhóm để tính ROC-AUC'}. "
            f"Luật có recall {fmt(rules['recall'])}, FPR {fmt(rules['fpr'])}. Kết hợp OR có recall {fmt(combined['recall'])}, "
            f"FPR {fmt(combined['fpr'])}. Các đối chứng toàn dương/toàn âm, social, GPS thiếu, nhóm thiết bị và hồ sơ được lưu trong JSON.",
            '', '## Thực nghiệm TN01–TN10', '',
            f"- TN01 xác minh {integrity['equal']}/{integrity['images']} SHA-256 trùng, {integrity['changed']} khác, {integrity['failed']} lỗi.",
            '- TN02–TN03 so sánh ở bảng trên. Phạm vi hiện có là thăm dò khi chưa có Final Test V3.',
            '- TN04–TN06 bao gồm kịch bản, độ khó, nhãn bản chất, xử lý hợp pháp, social, GPS thiếu và rewrite-control.',
            '- TN07 ablation trên Validation theo nhóm. Các nhóm vắng khỏi cấu hình được đánh dấu NOT_TESTED.',
            '- TN08 so sánh luật, Isolation Forest và hợp OR. Kết quả Validation chưa xác nhận giá trị bổ sung trên dữ liệu độc lập.',
            '- TN09 mô tả thiết bị chưa gặp và cấp hồ sơ trên Validation. Đánh giá tổng quát hóa độc lập vẫn chờ Final Test.',
            f"- TN10 dùng seed 42/73/101 trên Validation. ExifTool {results['performance']['exif_seconds']:.2f} giây trên "
            f"{results['performance']['exif_images']} ảnh, xây dựng đặc trưng {results['performance']['feature_seconds']:.3f} giây "
            f"đo trong bước đọc metadata, đánh giá các cấu hình {results['performance']['comparison_seconds']:.2f} giây.", '',
            '| Nhóm bỏ | Trạng thái | ROC-AUC Validation | Recall | FPR |','|---|---|---:|---:|---:|']
    for name, entry in diagnostics['ablation'].items():
        m = entry.get('policy',{}).get('metrics',{})
        out.append(f"| {name} | {entry['status']} | {fmt(m.get('roc_auc'))} | {fmt(m.get('recall'))} | {fmt(m.get('fpr'))} |")
    out += ['', '[Ablation và seed](v3/evaluation/diagnostics_validation.json) · '
            '[Biểu đồ điểm, recall, FPR và kịch bản](v3/charts/comparison_scores_subgroups.png) · '
            '[Biểu đồ thiết bị](v3/charts/devices.png) · [Chẩn đoán V2](v3/root_cause_analysis.md).',
            '', '## Bàn giao', '',
            f"{len(archive)} dấu SHA-256 của hiện trạng V1/V2 được đối chiếu. "
            f"Pytest {test}. GUI phân tích {gui.get('analyzed',0)} JPEG và lưu {gui.get('screenshots',0)} ảnh thật. "
            'IF-V2 tiếp tục mặc định. IF-V3 có trong chế độ thực nghiệm. Quy mô dẫn xuất giới hạn tối đa hai ca can thiệp mỗi ảnh nguồn.',
            '', '[README](../README.md) · [Nhật ký pytest](v3/logs/pytest.txt) · [Ảnh GUI](v3/screenshots/experiments.png) · '
            '[JSON mẫu](v3/reports/representative_images.json) · [PDF mẫu](v3/reports/representative_images.pdf) · '
            '[Bảo toàn V1/V2](v3/preserved_sha256.json).', '']
    (ROOT / 'outputs/V3_FINAL_REPORT.md').write_text('\n'.join(out), encoding='utf-8')
    print(statuses)


if __name__ == '__main__':
    main()
