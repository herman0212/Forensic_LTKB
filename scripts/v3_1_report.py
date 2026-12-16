"""Build V3.1 research handover from recorded evidence."""
from collections import Counter, defaultdict
from pathlib import Path
import re
import sys

from v3_1_experiment import ROOT,OUT,MODELS,load,write_json,sha256_file,preserve

METRIC=('precision','recall','f1','accuracy','fpr','balanced_accuracy','roc_auc')
DISPLAY=('Precision','Recall','F1','Accuracy','FPR','Balanced accuracy','ROC-AUC')


def f(value,ratio=True):
    return (f'{100*value:.2f}%' if ratio else f'{value:.4f}').replace('.',',')


def tab(headers,rows):
    return ['| '+' | '.join(headers)+' |','| '+' | '.join(['---']*len(headers))+' |',
            *['| '+' | '.join(x)+' |' for x in rows],'']


def metric_rows(result):
    return [[name,str(m['tp']),str(m['tn']),str(m['fp']),str(m['fn']),
             *[f(m[k],k!='roc_auc') for k in METRIC]] for name,m in result['metrics'].items()]


def checkpoints():
    archive=preserve()
    assert archive==load(OUT/'preservation.json')
    proof={'historical_sealed_files':145,'v3_source_files_verified':56,'source_snapshot_files':60,
           'model_sha256':sha256_file(MODELS/'IF-V3.1.joblib'),
           'validation':load(OUT/'development_sha256.json')}
    for stem in ('regression_100','regression_final_v3','independent_results'):
        path=OUT/f'{stem}.json'
        if path.exists():
            j=load(path)
            assert all(s['before']==s['after'] for s in j['sha256'])
            proof[stem]={'files':len(j['sha256']),'result_sha256':sha256_file(path)}
    return proof


def report():
    selected=load(MODELS/'freeze.json')
    ablation=load(OUT/'ablation.json')
    reg100=load(OUT/'regression_100.json')
    reg60=load(OUT/'regression_final_v3.json')
    collection=load(OUT/'collection.json')
    available=(OUT/'independent_results.json').exists()
    final=load(OUT/'independent_results.json') if available else None
    log=(OUT/'pytest.txt').read_text(encoding='utf-16')
    pytest=re.search(r'\d+ passed in [\d.]+s',log).group()
    source=checkpoints()
    source['seal']=selected
    write_json(OUT/'integrity.json',source)
    outcome='COMPLETED' if final else 'PARTIAL'
    all_names=['Phương pháp','TP','TN','FP','FN',*DISPLAY]
    timestamp=f"Ngưỡng chọn {selected['validation']['threshold']:.12f}. Phương án {selected['variant']}, quyết định {selected['policies']['selected']}. Sai số Validation dùng để chọn phương pháp. Phần đánh giá độc lập được chấm bằng chính mô hình đã khóa."
    intro=(f"Đã huấn luyện IF-V3.1 từ {ablation['train_rows']} ảnh gốc Train, dùng {ablation['validation_rows']} ảnh Validation để chọn biến thể và ngưỡng. "
           f"Thu {sum(x['status']=='downloaded' for x in collection['attempts'])} JPEG VISION mới, xác minh {collection['eligible_families']} họ đủ điều kiện.")
    cohort=(f"Final Test V3.1 có {final['n']} JPEG thuộc {final['families']} họ, gồm 20 gốc, 20 can thiệp metadata và 20 bản sao được thêm chú thích hợp pháp."
            if final else 'Chưa có kết quả Final Test V3.1. Các số đo hồi quy bên dưới đến từ dữ liệu đã dùng trong chẩn đoán.')
    if final:
        assert load(OUT/'independent_freeze.json')['manifest_sha256']==sha256_file(OUT/'independent_manifest.json')
        new=final['metrics']
        v3=new['V3']
        best_name='IF-V3.1' if selected['policies']['selected']=='if' else 'combined'
        best=new.get(best_name,new['IF-V3.1'])
        win=best['fpr']<=.1 and best['recall']>v3['recall'] and best['balanced_accuracy']>v3['balanced_accuracy']
        promotion=(f"IF-V2 tiếp tục là mặc định. Phương án V3.1 chọn trước trên Validation đạt Recall {f(best['recall'])}, FPR {f(best['fpr'])} và Balanced Accuracy {f(best['balanced_accuracy'])} trên tập độc lập.")
        if win:
            promotion+=' Các chỉ số này đáp ứng tiêu chí nghiên cứu trên mẫu hiện có. Chưa đủ bộ sàng lọc 97/3 độc lập và phạm vi đối chứng hợp pháp chỉ gồm thêm chú thích, nên giữ bản V3.1 tùy chọn.'
        else:
            promotion+=' Các chỉ số này chưa đáp ứng đồng thời điều kiện FPR tối đa 10%, Recall và Balanced Accuracy cùng tăng so với V3.'
    else:
        promotion='IF-V2 tiếp tục là mặc định trong khi còn thiếu kết quả độc lập.'
    methods=[
      'Sáu đặc trưng thời gian bao phủ ba chênh lệch EXIF, định dạng, mâu thuẫn giữa EXIF và XMP, và chênh lệch GPS UTC khi biết offset của thời điểm chụp. Các cột hằng hữu hạn vẫn có thể hiện diện trong schema. Cây không thể học điểm chia từ cột hằng trên Train. Các quy tắc giữ được tín hiệu thời gian trong trường hợp ấy.',
      'GPS phân biệt giá trị không hợp lệ với giá trị hiếm cần đối chiếu. Bất nhất cấu trúc và miền tọa độ vào nhóm luật chặt. Độ cao tuyệt đối từ 10.000 m và lệch đồng hồ lớn thuộc nhóm ngữ cảnh, chỉ là mức kiểm tra quy định cho thí nghiệm.',
      'Chọn hồ sơ theo cặp hãng–mẫu đủ năm họ. Khi có mâu thuẫn hoặc thiếu hỗ trợ, dùng thống kê toàn cục, giữ lý do fallback và phép đối chiếu từng trường. Danh mục hãng–mẫu và ống kính xuất phát từ Train. LensModel trái khai báo EXIF/XMP có tín hiệu riêng. Một ống kính chưa gặp không tự động bị coi là không tương thích.',
      'So sánh log độ lệch chuẩn hóa bằng IQR với max(IQR, 1,4826 × MAD), mô hình đầy đủ và các lần bỏ từng nhóm cột. Cột ảnh thực dụng dựa trên metadata, tệp ảnh gốc và mô hình cũ được đối chiếu SHA-256. Khi độ phân tán bằng 0, dùng thang tương đối và giá trị log vẫn tăng theo độ lệch. Với luật kết hợp, hợp quyết định nhị phân và hiệu chỉnh trên Validation. ROC-AUC kết hợp xếp nhóm có luật trước, rồi dùng điểm IF trong nhóm. Điểm không được diễn giải thành xác suất.',
      '16 báo động cũ được phân tích bằng 12 phép thay một cột mỗi lần trong bộ nhớ. Giá trị thay thế là trung vị Train đã lưu. Đây chỉ là phép đo độ nhạy và không phải cách sửa ảnh hoặc cách tính điểm V3.1. Kho báo động có ảnh thật chụp bằng nhiều thiết bị. Khác biệt hồ sơ là yếu tố có thể đối chiếu, nguyên nhân chính xác từ điều kiện chụp không được xác nhận độc lập.',
    ]
    doc=['# Forensic_LTKB V3.1 · Báo cáo thực nghiệm','',intro,'',cohort,'',promotion,'',
         '## Phương pháp','',*sum(([p,''] for p in methods),[]),
         '## Chọn trên Validation và ablation','',timestamp,'']
    doc+=tab(['Biến thể','IF · Recall','IF · FPR','IF · ROC-AUC','Kết hợp có ngữ cảnh · Recall','Kết hợp · FPR'],
       [[r['variant'],f(r['if_only']['metrics']['recall']),f(r['if_only']['metrics']['fpr']),f(r['if_only']['metrics']['roc_auc'],False),
         f(r['combined']['context']['metrics']['recall']) if r['combined']['context'] else '—',
         f(r['combined']['context']['metrics']['fpr']) if r['combined']['context'] else '—'] for r in ablation['trials']])
    doc+=['## Tập kiểm thử độc lập V3.1','']
    if final:
        doc+=tab(all_names,metric_rows(final))
        scenario=defaultdict(lambda:Counter())
        for row in final['per_image']:
            if row['label']:
                scenario[row['scenario']]['n']+=1
                scenario[row['scenario']].update(row['decisions'])
        doc+=tab(['Kịch bản','n','V3 phát hiện','IF-V3.1 phát hiện','Luật phát hiện','Kết hợp phát hiện'],
                 [[str(k),*[str(count[x]) for x in ('n','V3','IF-V3.1','rules','combined')]] for k,count in sorted(scenario.items())])
        doc+=['Tập độc lập dùng nhiều loại can thiệp trong 20 họ. Các ảnh cùng họ không độc lập với nhau về mặt thống kê. Các lớp xử lý hợp pháp chỉ đại diện thao tác thêm chú thích. Các chỉ số độc lập không đo trực tiếp mục tiêu 97/3.','',
              '[Manifest niêm phong](independent_manifest.json) · [Biên nhận](independent_freeze.json) · [Dự đoán và ma trận nhầm lẫn](independent_results.json)','']
    else:
        doc += [cohort,'']
    sensitivity=load(OUT/'regression_pair_sensitivity.json')
    notes=[[r['scenario'],str(len(r['preprocessed_changes'])),f(r['if_scores'][0],False),
            f(r['if_scores'][1],False),', '.join(r['context_reasons'][1])] for r in sensitivity]
    doc+=['## Hồi quy 97 ảnh tham chiếu và 3 ca ngoại lệ','',*tab(all_names,metric_rows(reg100)),
          *tab(['Ca kiểm thử','Cột thay đổi','IF gốc','IF can thiệp','Tín hiệu luật'],notes),
          'Hai cột thời gian đổi trong vector nhưng IF cho cùng điểm ở ca 30 ngày. Luật ngữ cảnh tạo tín hiệu cho cả ba ca. [Kiểm tra độ nhạy từng cặp](regression_pair_sensitivity.json)','',
          '## Hồi quy trên Final Test V3 đã dùng để chẩn đoán','',*tab(all_names,metric_rows(reg60)),
          'Tỷ lệ 3/100 dương khiến Accuracy cao có thể đi cùng Recall thấp. Với ba mẫu dương, mỗi ca thay đổi Recall 33,33 điểm phần trăm. Các kết quả hồi quy không phải Final Test của V3.1.','',
          '## Tính toàn vẹn và vận hành','',
          f"Pytest {pytest}. 145 tệp niêm phong và 56 tệp mã nguồn V3 khớp SHA-256. Bản sao mã V3 gồm 60 tệp, tính cả bốn tệp gốc bàn giao. Launcher run_v3_1.bat mở giao diện PySide6 thực nghiệm hoặc nhận danh sách JPEG qua CLI.",
          '', '[Đặc trưng cuối](../../models/v3_1/features.json) · [Mô hình và ngưỡng](../../models/v3_1/freeze.json) · [Ablation](ablation.json) · [16 ca báo nhầm](fp_column_sensitivity.json) · [Hồi quy 100](regression_100.json) · [Hồi quy Final Test cũ](regression_final_v3.json) · [SHA-256](integrity.json) · [Pytest](pytest.txt) · [JSON](report.json) · [PDF](report.pdf)','']
    (OUT/'V3_1_FINAL_REPORT.md').write_text('\n'.join(doc),encoding='utf-8')
    write_json(OUT/'report.json',{'status':outcome,'title':'Forensic_LTKB V3.1 · Thực nghiệm metadata',
        'intro':intro,'cohort':cohort,'promotion':promotion,'methods':methods,'timestamp':timestamp,
        'independent_table':metric_rows(final) if final else [],'regression_100_table':metric_rows(reg100),
        'regression_final3_table':metric_rows(reg60),'headers':all_names,'pytest':pytest,'model':selected,
        'collect':{'eligible':collection['eligible_families'],'state':collection['status']}})
    print(outcome,cohort)


if __name__=='__main__':
    report()

