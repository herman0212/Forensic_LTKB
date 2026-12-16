"""Render the V3 acceptance decision from frozen receipts and actual results."""

from collections import Counter
from datetime import datetime, timezone

from core.sha256 import sha256_file
from scripts.accept_v3_final import RESULTS, FINAL, CONTROLS, preserved
from scripts.collect_vision import LEDGER, OUT as STAGE, PILOT, PLAN, ROOT, load
from scripts.prioritize_vision_test import OUT
from scripts.survey_metadata import write_json
from scripts.v3_dataset import BASE as V3_BASE, MANIFEST, TARGET


def fmt(value):
    return '—' if value is None else f'{value:.3f}'


def latest_transfer():
    records = load(LEDGER).values()
    completed = [row for row in records if row['status'] == 'downloaded']
    recent = sorted((row for row in completed if row.get('checked_at')), key=lambda row: row['checked_at'])[-25:]
    elapsed = (datetime.fromisoformat(recent[-1]['checked_at']) - datetime.fromisoformat(recent[0]['checked_at'])).total_seconds()
    run = load(STAGE/'collection_run.json')
    return dict(captured=datetime.now(timezone.utc).isoformat(), native_with_pilot=len(load(PILOT))+len(completed),
                target=len(load(PILOT))+len(load(PLAN)['rows']), state=run,
                recent_starts=len(recent), recent_span_minutes=elapsed/60,
                recent_starts_per_minute=(len(recent)-1)/(elapsed/60) if elapsed else None,
                errors=dict(Counter(row.get('error','') for row in records if row['status']=='error')),
                http_status=dict(Counter(str(row.get('http_status')) for row in records if row.get('http_status'))),
                resumed=sum(row.get('resumed_bytes',0) > 0 for row in completed),
                instrumented=sum('seconds' in row for row in completed))


def metrics_table(outcomes, names):
    out = ['| Phiên bản | TP | TN | FP | FN | Precision | Recall | F1 | Acc. | BA | FPR | ROC-AUC | AP |',
           '|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|']
    for name in names:
        m = outcomes[name]['test']
        out.append('| ' + ' | '.join([name, *[str(m[k]) for k in ('tp','tn','fp','fn')],
              *[fmt(m[k]) for k in ('precision','recall','f1','accuracy','balanced_accuracy','fpr','roc_auc','average_precision')]])+' |')
    return out


def main():
    sealed_files = preserved()
    qc = load(OUT/'final_test/candidate_qc.json')
    dev_rows = load(MANIFEST)
    review = load(OUT/'nature_audit/results.json')
    acquisition = latest_transfer()
    write_json(OUT/'download_status.json', acquisition)
    inventory = load(OUT/'vision_inventory.json')
    plan = load(OUT/'final_test_protocol.json')
    priority = load(OUT/'queue_priority.json')
    final = load(RESULTS, {})
    ready = bool(final)
    final_rows = load(FINAL, []) if ready else []
    final_controls = load(CONTROLS, []) if ready else []
    reference = load(V3_BASE/'evaluation/results.json')
    models = final['models'] if ready else reference['models']
    v3 = models['V3' if ready else 'IF-V3']
    target_rows = dev_rows + final_rows
    counts = Counter(row['label'] for row in target_rows)
    orig = [row for row in target_rows if row['label']=='original']
    groups = {row['family_id'] for row in orig}
    old_v3 = load(V3_BASE/'dataset/rewrite_controls.json')
    controls = len(old_v3) + len(final_controls)
    software_receipt = load(OUT/'software/export_receipt.json', {})
    parts = load(OUT/'software/pdf_render.json', {})
    raw = (OUT/'pytest.txt').read_bytes()
    codec = 'utf-16' if raw.startswith((b'\xff\xfe', b'\xfe\xff')) else 'utf-8-sig'
    log = raw.decode(codec, errors='replace').strip().splitlines()[-1].strip('= ')
    test = '66 passed' in log and ' failed' not in log and ' error' not in log
    core = {file.name for file in (ROOT/'core').glob('*.py')} == {'__init__.py','exiftool.py','isolation_forest.py','sha256.py'}
    software = bool(core and test and software_receipt.get('hash_equal') == 2 and
                    software_receipt.get('json') == 'PASS' and software_receipt.get('pdf') == 'PASS' and
                    parts.get('rendered') == software_receipt['pages'])
    intact = review['integrity']['equal'] == review['integrity']['images']
    if ready:
        intact = intact and final['integrity']['equal'] == final['integrity']['images']
    m = v3['test']
    ci = final.get('paired_v3_minus_v2',{}).get('paired_ci95',{}).get('roc_auc')
    thresholds = plan['default_upgrade']
    credible = bool(ready and ci and ci[0] > thresholds['lower_ci_delta_auc_over_v2_gt'] and
                    m['roc_auc'] >= thresholds['auc_min'] and m['recall'] >= thresholds['recall_min']
                    and m['fpr'] <= thresholds['fpr_max'])
    status = 'SUPPORTED' if credible else 'NOT_SUPPORTED' if ready else 'INCONCLUSIVE'
    dataset_ready = counts == TARGET
    status_lines = {
        'SOFTWARE_STATUS': 'PASS' if software else 'FAIL', 'DATASET_STATUS': 'READY' if dataset_ready else 'PARTIAL',
        'FINAL_TEST_STATUS': 'READY' if ready else 'NOT_READY', 'MODEL_VALIDATION_STATUS': status,
        'INTEGRITY_STATUS': 'PASS' if intact else 'FAIL', 'TEST_STATUS': 'PASS' if test else 'FAIL',
        'FINAL_ACCEPTANCE_STATUS': 'PASS' if software and dataset_ready and ready and intact else
                                   'PARTIAL' if software and intact else 'FAIL',
    }
    state = acquisition['state']
    reasons = qc['reasons']
    scope = 'Final Test V3' if ready else 'Validation V3 đã lưu, chỉ để đối chiếu phát triển'
    report = ['# Nghiệm thu cuối Forensic_LTKB V3', '', '~~~text',
              *[f'{key}: {value}' for key,value in status_lines.items()], '~~~', '',
              '## Dataset và tải VISION', '',
              f'{len(target_rows)} JPEG trong phạm vi V3, {len(groups)} họ ảnh nguồn độc lập theo nhóm đã kiểm toán, '
              f'{len({row["model_key"][0] for row in orig})} hãng và {len({tuple(row["model_key"]) for row in orig})} cặp hãng–mẫu. '
              f'{controls} rewrite-control lưu riêng. Manifest Train và Validation giữ nguyên.', '',
              '| Nhóm | JPEG hiện có | Mục tiêu | Còn thiếu |','|---|---:|---:|---:|']
    for key, title in [('original','Gốc'),('manipulated','Can thiệp'),('benign_processed','Xử lý hợp pháp')]:
        report.append(f'| {title} | {counts[key]} | {TARGET[key]} | {TARGET[key]-counts[key]} |')
    report += ['', f"Nhật ký tải có {acquisition['native_with_pilot']}/{acquisition['target']} JPEG gốc kể cả pilot. "
               f"Kiểm kê SHA-256 xác nhận {inventory['verified']} ảnh gốc ở lần kiểm tra riêng. "
               f"Bản ghi điều phối gần nhất ghi PID {state['pid']}, pha {state['phase']}.", '',
               f"Cửa sổ {acquisition['recent_starts']} lượt tải thành công gần nhất trải {acquisition['recent_span_minutes']:.1f} phút theo thời điểm bắt đầu ghi sổ, "
               f"tương đương {fmt(acquisition['recent_starts_per_minute'])} lượt/phút theo quan sát. "
               f"Lỗi còn trong nhật ký: {acquisition['errors'] or 'không ghi nhận'}. "
               'Có phản hồi thiếu byte; dữ liệu nhật ký chưa đủ để quy tốc độ thấp riêng cho máy chủ hoặc tuyến mạng. '
               'Nguồn chính thức công bố danh mục URL theo tệp; khảo sát chưa tìm được bản phân phối JPEG gốc khác được xác nhận. '
               '[Kho VISION](https://lesc.dinfo.unifi.it/VISION/) · [Hướng dẫn và giấy phép](https://lesc.dinfo.unifi.it/VISION/README.txt) · '
               '[Bài báo VISION](https://link.springer.com/article/10.1186/s13635-017-0067-2).', '',
               f"Đã ưu tiên {priority['promoted']} URL native ít khả năng trùng ảnh lịch sử, giữ tối đa hai kết nối của lượt tải hiện tại. "
               'Trình tải chỉ nối byte khi Content-Range và phiên bản máy chủ khớp, quay về tải cả tệp nếu máy chủ trả 200, và giữ thời gian Retry-After chung. '
               'Kiểm thử nhánh HTTP đã chạy ngoại tuyến. Lô tải đã khởi động tiếp tục theo hàng đợi cũ; các lô sau nạp thứ tự ưu tiên và mã mới. '
               f"Nhật ký có {acquisition['instrumented']} lượt đã ghi thời lượng theo mã mới, {acquisition['resumed']} lượt đã nối byte. "
               '[Kiểm kê](v3_acceptance/vision_inventory.json) · [Trạng thái tải](v3_acceptance/download_status.json) · '
               '[Hàng đợi](v3_acceptance/queue_priority.json) · [Kiểm thử ngoại tuyến](v3_acceptance/software/collector_offline_checks.json).', '',
               '## Điều kiện và kiểm toán Final Test', '',
               f"Điều kiện định trước gồm {plan['min_families']} họ từ ít nhất {plan['min_physical_devices']} thiết bị, ưu tiên "
               f"{plan['preferred_families']}–{plan['max_families']} họ nếu có, đủ 18 tổ hợp M01–M06 và độ khó, "
               f"ít nhất {plan['benign_min']} ảnh xử lý hợp pháp, {plan['rewrite_min']} rewrite-control và hai nhóm bản chất can thiệp. "
               'Chỉ dùng JPEG native theo danh mục chính thức. Sàng lọc ID và SHA-256 với manifest V1/V2/V3, khoảng số thứ tự ≤ 2 cùng máy, '
               'pHash Hamming ≤ 10, và thiết bị/mẫu khác tập phát triển V3. Một ảnh nguồn đại diện cho mỗi họ.', '',
               f"Đã đối chiếu {qc['compared_historical_originals']} ảnh gốc lịch sử. Có {qc['verified_families']} họ hợp lệ sơ bộ trên "
               f"{qc['devices']} thiết bị. Loại {reasons.get('historical_parent_or_sha256',0)} ứng viên vì ID hoặc SHA-256 lịch sử, "
               f"{reasons.get('historical_native_serial_gap_at_most_2',0)} ứng viên vì số thứ tự sát ảnh lịch sử. "
               'pHash và số thứ tự chỉ sàng lọc gần trùng, vẫn có thể bỏ sót cảnh giống nhau. '
               '[Thể thức niêm phong](v3_acceptance/final_test_protocol.json) · [Đối chiếu ứng viên](v3_acceptance/final_test/candidate_qc.json).', '',
               'Đã mở Final Test sau khi niêm phong, chỉ chấm bằng ba mô hình và ngưỡng đã lưu.'
               if ready else 'Final Test chưa đạt ngưỡng họ ảnh, chưa đóng băng manifest và chưa chấm điểm. '
                             'Bước kiểm tra dùng khóa riêng và được gọi ở cuối các lô tải sau khi có đủ ứng viên sơ bộ.', '',
               f'## So sánh V1, V2 và V3 · {scope}', '',
               *metrics_table(models, ('V1','V2','V3' if ready else 'IF-V3')), '']
    if ready:
        report += [f"Chấm {len(final_rows)} JPEG từ {final['manifest']['families']} họ, "
                   f"{final['manifest']['devices']} thiết bị. "
                   'JSON gồm từng kịch bản, độ khó, bản chất, nhóm xử lý hợp pháp, rewrite-control, thiết bị và khoảng tin cậy theo họ. '
                   '[Kết quả](v3_acceptance/final_test/results.json) · [Biên nhận](v3_acceptance/final_test/freeze_receipt.json).', '']
    else:
        report += ['Các độ đo trong bảng là kết quả Validation đã lưu. Tập này từng được dùng trong phát triển V3. '
                   '[Kết quả Validation](v3/evaluation/results.json).', '']
    report += ['## Kiểm toán ROC-AUC mâu thuẫn metadata', '',
               f"Tái lập ROC-AUC {review['replay_auc']:.6f}. Dương gồm {review['all_nature'].get('explicit_inconsistency',0)} ca mâu thuẫn xác minh, "
               f"âm gồm {review['all_nature'].get('plausible_change',0)} ca thay đổi hợp lý; "
               f"{review['all_nature'].get('metadata_removal',0)} ca xóa metadata đứng ngoài phép so cặp này. "
               'Đã đối chiếu toàn bộ nhãn can thiệp với thao tác và metadata nguồn. '
               'Dấu điểm khớp −score_samples. ROC-AUC scikit-learn khớp tỷ lệ cặp dương có điểm lớn hơn âm, tính nửa điểm khi bằng nhau. '
               'Kết quả công bố được giữ nguyên.', '',
               f"Điểm giữa của nhóm mâu thuẫn {fmt(review['groups']['explicit']['scores']['p10_p50_p90'][1])}, "
               f"nhóm thay đổi hợp lý {fmt(review['groups']['plausible']['scores']['p10_p50_p90'][1])}. "
               f"IF-V3 cảnh báo {review['groups']['explicit']['flagged']}/{review['groups']['explicit']['scores']['n']} ca mâu thuẫn và "
               f"{review['groups']['plausible']['flagged']}/{review['groups']['plausible']['scores']['n']} ca hợp lý. "
               f"Khoảng bootstrap 95% theo {review['bootstrap']['families']} họ "
               f"[{fmt(review['bootstrap']['ci95'][0])}, {fmt(review['bootstrap']['ci95'][1])}].", '',
               '| Nhóm | Mâu thuẫn | Hợp lý | ROC-AUC |','|---|---:|---:|---:|']
    for name, info in review['by_scenario'].items():
        report.append(f"| {name} | {info['explicit']['n']} | {info['plausible']['n']} | {fmt(info['auc'])} |")
    report += ['', 'Đối chứng trên cùng cặp nhãn: ' + ', '.join(f"{name} {fmt(info['auc'])}" for name,info in review['models'].items()) + '. '
               'Đặc trưng quan hệ cho AUC cao hơn hồ sơ trong phép so này, cả hai còn dưới 0,5. '
               f"IF-V3 cảnh báo {review['groups']['rewrite']['flagged']}/{review['groups']['rewrite']['scores']['n']} rewrite-control. "
               f"Điểm giữa tỷ lệ metadata thiếu ở nhóm mâu thuẫn là {fmt(review['groups']['explicit']['median_missing'])}, "
               f"nhóm hợp lý là {fmt(review['groups']['plausible']['median_missing'])}. "
               'Tín hiệu thiếu metadata và thay đổi ExifTool cần được xem cùng khác biệt kịch bản. Các kết quả phát triển chưa xác định quan hệ nhân quả. '
               '[Kiểm toán mâu thuẫn đầy đủ](v3_acceptance/nature_audit/results.json).', '',
               f'## Giá trị bổ sung của Isolation Forest · {scope}', '',
               '| Phương pháp | TP | FP | Recall | FPR | Balanced accuracy |','|---|---:|---:|---:|---:|---:|']
    for title, m in [('Luật',v3['comparison']['rules']),('Isolation Forest',v3['test']),('Luật hoặc Isolation Forest',v3['comparison']['union'])]:
        report.append(f"| {title} | {m['tp']} | {m['fp']} | {fmt(m['recall'])} | {fmt(m['fpr'])} | {fmt(m['balanced_accuracy'])} |")
    report += ['', 'Quy tắc kết hợp OR đã cố định trước. Đánh giá mâu thuẫn metadata và phát hiện lịch sử can thiệp là hai nhiệm vụ riêng. '
               'IF-V2 vẫn là mặc định và IF-V3 giữ lựa chọn thực nghiệm.', '',
               '## Phần mềm và bảo toàn', '',
               f'{sealed_files} tệp đã niêm phong khớp SHA-256, gồm mô hình và biên nhận, manifest Train/Validation, '
               'kết quả V1–V3 và bộ kiểm thử. Core giữ bốn tệp nguồn và GUI giữ bố cục hiện có.', '',
               f"SHA-256 kiểm toán Validation khớp {review['integrity']['equal']}/{review['integrity']['images']}. "
               f"Xuất lại JSON/PDF với {software_receipt.get('hash_equal',0)} JPEG và render {parts.get('rendered',0)} trang PDF. "
               f"Pytest {log}. [Niêm phong](v3_acceptance/freeze_existing.json) · [SHA-256](v3_acceptance/nature_audit/integrity.json) · "
               '[Kết quả pytest](v3_acceptance/pytest.txt) · [JSON mẫu](v3_acceptance/software/validation_examples.json) · '
               '[PDF mẫu](v3_acceptance/software/validation_examples.pdf) · [Bàn giao V3](V3_FINAL_REPORT.md).', '']
    path = ROOT/'outputs/FINAL_ACCEPTANCE_REPORT.md'
    temporary = path.with_suffix('.md.tmp')
    temporary.write_text('\n'.join(report), encoding='utf-8')
    temporary.replace(path)
    print(status_lines)


if __name__ == '__main__':
    main()
