"""Report the eligibility gate without creating evaluation results."""
from collections import Counter
import json
from pathlib import Path
import re

from sklearn.metrics import confusion_matrix, roc_auc_score

from audit_candidates import OUT, ROOT, archived_rows, candidate_rows, load, protected_hashes, sha256_file, write_json

def score_table():
    # Only published aggregate and saved score evidence are read from the previous demo.
    legacy_path = Path(r'D:\GeoImageForensics\outputs\chapter3_final_20261124\controlled_experiment.json')
    demo = load(legacy_path)
    predictions = demo['numeric_predictions']
    outliers = set(demo['numeric_injected_indices'])
    labels = [int(p['index'] in outliers) for p in predictions]
    classified = [int(p['label']=='Anomaly') for p in predictions]
    matrix = confusion_matrix(labels,classified).tolist()
    assert len(labels)==100 and sum(labels)==3 and matrix==[[87,10],[0,3]]
    legacy = {'tp':3,'tn':87,'fp':10,'fn':0, **{k:demo['numeric_metrics'][k] for k in ('precision','recall','f1')},
              'accuracy':.90,'fpr':10/97,'balanced_accuracy':(1+87/97)/2,
              'roc_auc':roc_auc_score(labels,[p['anomaly_score'] for p in predictions])}
    final = load(ROOT/'outputs/v3_acceptance/final_test/results.json')['models']['V3']['test']
    assert [final[k] for k in ('tp','tn','fp','fn')]==[12,30,10,8]
    return legacy, final, sha256_file(legacy_path)

FIELDS = [('tp','TP'),('tn','TN'),('fp','FP'),('fn','FN'),('precision','Precision'),
          ('recall','Recall'),('f1','F1-score'),('accuracy','Accuracy'),('fpr','FPR'),
          ('balanced_accuracy','Balanced Accuracy'),('roc_auc','ROC-AUC')]

def format_value(key,value):
    if key in ('tp','tn','fp','fn'):
        return str(value)
    return (f'{value:.3f}' if key=='roc_auc' else f'{100*value:.2f}%').replace('.',',')

def report():
    audit = load(OUT/'eligibility_audit.json')
    integrity = load(OUT/'sha256.json')
    assert protected_hashes()==integrity['protected_original_files']
    assert audit['protocol_sha256']==sha256_file(OUT/'protocol.json')
    assert 0<audit['eligible_families']<100
    assert len(integrity['checks']) == audit['jpeg_sha256_verified']
    assert all(r['sha256_before']==r['sha256_after'] and r['matches_published_receipt'] for r in integrity['checks'])
    assert sum(audit['reasons'].values())+audit['eligible_rows']==audit['candidate_jpegs']
    test_text=(OUT/'pytest.txt').read_text(encoding='utf-16')
    test=re.search(r'\b66 passed in [0-9.]+s\b',test_text).group()
    archive_ids={r['image_id'] for r in archived_rows()}
    missing=[r['image_id'] for r in audit['rejected'] if r['reason']=='missing_download_receipt']
    assert set(missing).issubset(archive_ids)
    native_ids={r['image_id'] for r in candidate_rows()}
    native_files={p.stem for folder in ('dataset/pilot','dataset/source/vision')
                  for p in (ROOT/folder).rglob('*')
                  if p.is_file() and p.suffix.lower() in ('.jpg','.jpeg','.jpe')}
    assert native_ids == native_files
    social=load(ROOT/'outputs/stage2/milestone_b/vision_social.json')
    approved=[r for r in social.values() if r['status']=='downloaded']
    assert all(r['parent_id'] in native_ids for r in approved)
    legacy, final, legacy_sha=score_table()
    columns=load(ROOT/'models/v3/IF-V3.json')['preprocessor']['order']
    assert len(columns)==12
    n=audit['eligible_families']
    count_missing=audit['family_shortfall']
    header = 'Thực nghiệm ngoại lệ metadata có kiểm soát · Forensic_LTKB V3'
    summary=f"Trạng thái BLOCKED. Kiểm toán tìm được {n}/100 họ JPEG VISION đủ điều kiện trên {audit['eligible_devices']} thiết bị. Còn thiếu {count_missing} họ độc lập để lập tập 97 ảnh tham chiếu và 3 ảnh ngoại lệ."
    audit_lines=[
        f"Kiểm tra {audit['candidate_jpegs']} JPEG native trong pilot và kho tải. Có {audit['jpeg_sha256_verified']} JPEG đối chiếu được SHA-256 trước và sau kiểm toán với biên nhận. 15 JPEG thiếu biên nhận riêng đều đã xuất hiện trong tập lịch sử.",
        "Trong các mục có biên nhận, loại 222 JPEG do trùng ID ảnh, parent_id hoặc SHA-256 lịch sử. Sau đó loại 29 JPEG có số thứ tự cách tối đa hai ảnh cùng thiết bị đã dùng và hai JPEG gần trùng theo pHash.",
        f"Đối chiếu {audit['archive_records']:,} bản ghi V1–V3, gồm ảnh đã can thiệp và rewrite-control, với {audit['archive_distinct_sha256']} nội dung có mã băm khác nhau. Dùng pHash 64 bit có hiệu chỉnh hướng với ngưỡng Hamming ≤ 10. Kết quả bao gồm đối chiếu với Final Test V3 đã công bố.",
        f"Kiểm kê lại đĩa khớp toàn bộ {audit['candidate_jpegs']} mục native. Cả {len(approved)} JPEG VISION mạng xã hội đều có parent_id trong kho native, nên không bổ sung họ mới.",
    ]
    scenario_lines=[
        'TIME — Dịch DateTimeOriginal thêm 30 ngày và giữ CreateDate, với điều kiện hai mốc ban đầu trùng nhau.',
        'GPS — Đặt độ cao thành 25.000 m trên mực biển, giữ nguyên vĩ độ và kinh độ hợp lệ của bản gốc.',
        'DEVICE — Đổi EXIF Make sang Canon và giữ Model gốc, với điều kiện hãng gốc khác Canon và Apple.',
    ]
    comparison=[
        'Demo cũ và thiết kế bổ sung cùng dùng tỷ lệ dương 3/100. Final Test V3 có 20/60 mẫu dương. Với chỉ 3% dương, bộ phân loại luôn báo âm đạt 97% Accuracy dù Recall bằng 0%. Accuracy và Precision vì thế cần đọc cùng FPR, Recall và số mẫu.',
        'Isolation Forest của demo học từ tập gốc và được chấm trên bản sao của chính các bản ghi đó. Ba dòng dương được tạo trong bảng đặc trưng bằng cách tăng mạnh dung lượng, chiều rộng, chiều cao và MAE tái nén. Demo có bài kiểm tra luật GPS và thời gian riêng. Các chỉ số tham khảo lấy từ nhánh ngoại lệ số.',
        'Thiết kế bổ sung dùng các họ VISION độc lập với V1–V3, ghi thay đổi EXIF trên bản sao JPEG và giữ IF-V3 đã niêm phong. 12 cột thực nhận phản ánh GPS, phơi sáng, hướng ảnh và độ lệch so với hồ sơ tham chiếu. Thời gian và tên hãng không phải cột đầu vào trực tiếp. Mâu thuẫn do con người đọc thấy có thể không làm thay đổi điểm IF-V3.',
        'Final Test V3 gồm sáu kịch bản can thiệp metadata, ba mức khó, ảnh gốc và ảnh xử lý hợp pháp. Rewrite-control được đánh giá riêng. Tập bổ sung dự kiến đo ba ngoại lệ đã định trước với mẫu âm là JPEG VISION gốc.',
        'Nếu phát hiện đủ 3/3 ngoại lệ, Recall 100% chỉ mô tả ba trường hợp đó. Khoảng tin cậy nhị thức chính xác 95% cho 3/3 là 29,2%–100% nếu coi ba trường hợp là độc lập. Kết quả ấy không đủ chứng minh khả năng phát hiện tổng quát.',
    ]
    conclusion='Giao thức đã được ghi và băm trước khi kiểm toán. Chưa tạo bản sao can thiệp, chưa đóng băng manifest kiểm thử và chưa chạy dự đoán. Manifest ứng viên chỉ dùng để kiểm kê. Các chỉ số, ma trận nhầm lẫn và biểu đồ điểm cho tập bổ sung chưa có dữ liệu.'
    artifacts={'manifest_frozen':False,'image_copies_edited':0,'images_scored':0,'metric_status':'NOT_COMPUTED',
               'predictions':None,'anomaly_score_chart':None}
    manifest={'status':'CANDIDATES_ONLY','frozen':False,'protocol_sha256':audit['protocol_sha256'],
              'target':{'reference':97,'controlled_outliers':3,'unique_families':100},
              'verified_family_count':n,'family_shortfall':count_missing,
              'eligible_families':audit['eligible'],'assigned_test_rows':[]}
    write_json(OUT/'manifest.json',manifest)
    write_json(OUT/'confusion_matrix.json',{'status':'NOT_COMPUTED','order':{'rows':'truth [0,1]','columns':'prediction [0,1]'},
        'controlled_v3':None,'historical_demo':[[87,10],[0,3]],'final_test_v3':[[30,10],[8,12]]})
    audit_lines[2]=audit_lines[2].replace('1,407','1.407')
    rows=[[label,'Chưa đo',format_value(k,legacy[k]),format_value(k,final[k])] for k,label in FIELDS]
    write_json(OUT/'report.json',{'status':'BLOCKED_INSUFFICIENT_INDEPENDENT_FAMILIES','recorded':audit['recorded'],
        'title':header,'summary':summary,'audit':audit_lines,'scenarios':scenario_lines,'comparison':comparison,
        'conclusion':conclusion,'metrics':{'controlled_v3':{k:None for k,_ in FIELDS},
        'historical_demo':legacy,'final_test_v3':{k:final[k] for k,_ in FIELDS}},'formatted_metrics':rows,
        'historical_demo_evidence_sha256':legacy_sha,'if_v3_input_columns':columns,'artifacts':artifacts,
        'verification':{'pytest':test,'sealed_files':145,'source_files':56,'existing_final_test_unchanged':True,
                        'historical_results_sha256':integrity['protected_original_files']['outputs\\v3_acceptance\\final_test\\results.json']}})
    text=[f'# {header}','',summary,'',conclusion,'','## Kiểm toán họ ảnh','',*[f'- {p}' for p in audit_lines],
          '','## Kịch bản định trước','',*[f'- {p}' for p in scenario_lines],
          '','Chỉ sửa bản sao. ExifTool xác minh giá trị mục tiêu và ghi nhận các trường thay đổi ngoài dự kiến. SHA-256 đối chiếu ảnh gốc cùng bản sao trước và sau phân tích.',
          '','## Đối chiếu kết quả','', '| Chỉ số | V3 bổ sung | Demo cũ | Final Test V3 |','|---|---:|---:|---:|',
          *['| '+' | '.join(row)+' |' for row in rows],'',
          'FPR, Balanced Accuracy và ROC-AUC của demo được tính lại từ ma trận nhầm lẫn và điểm lưu của demo. [Minh chứng demo cũ](</D:/GeoImageForensics/outputs/chapter3_final_20261124/controlled_experiment.json>) · [Kết quả Final Test V3](../v3_acceptance/final_test/results.json)',
          '',*sum(([p,''] for p in comparison),[]),'## Kiểm chứng bản bàn giao','',
          f'ExifTool {audit["exiftool"]}. Pytest {test}. SHA-256 khớp cho 145 tệp niêm phong và 56 tệp mã nguồn. Các manifest, điểm và kết quả Final Test V3 khớp byte trước và sau kiểm toán.',
          '','[Giao thức](protocol.json) · [Manifest ứng viên](manifest.json) · [Kiểm toán chi tiết](eligibility_audit.json) · [SHA-256](sha256.json) · [Ma trận tham khảo](confusion_matrix.json) · [JSON](report.json) · [PDF](report.pdf) · [Pytest](pytest.txt)','']
    (OUT/'CONTROLLED_EXPERIMENT_REPORT.md').write_text('\n'.join(text),encoding='utf-8')


if __name__=='__main__':
    report()
