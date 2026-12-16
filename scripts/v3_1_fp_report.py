"""Render the V3.1 false-positive study from the frozen evaluation files."""
from collections import Counter, defaultdict
from pathlib import Path
import numpy as np
import re

from v3_1_fp_study import ROOT,OUT,SEAL,MODEL,RULE_SOURCE,load,write_json,sha256_file,snapshot

NAMES={'published':'V3.1 đã công bố','or':'OR mới','and':'AND mới','if':'IF độc lập','rules':'Luật độc lập',
       'severity':'Theo độ nghiêm trọng','confidence':'Theo độ tin cậy','level':'Phân cấp'}
COLS=('precision','recall','f1','accuracy','fpr','balanced_accuracy','roc_auc')
TITLE=['Phương pháp','TP','TN','FP','FN','Precision','Recall','F1','Accuracy','FPR','Balanced accuracy','ROC-AUC']
STANDARD='https://github.com/exiftool/exiftool/blob/master/lib/Image/ExifTool/GPS.pm'

def number(value,ratio=True):
    return (f'{value:.2%}' if ratio else f'{value:.4f}').replace('.',',')

def table(headers,rows):
    return ['| '+' | '.join(headers)+' |','| '+' | '.join(['---']*len(headers))+' |',
            *['| '+' | '.join(map(str,row))+' |' for row in rows],'']

def metrics(data):
    return [[NAMES[k],*[str(m[x]) for x in ('tp','tn','fp','fn')],
             *[number(m[x],x!='roc_auc') for x in COLS]] for k,m in data.items()]

def audit_report(regression):
    info=load(OUT/'fp_audit.json')
    selected=regression['selected']
    replay={event['image_id']:event for event in regression['per_image']}
    tabs=[]
    cases=Counter()
    for case in info['cases']:
        rule=case['rule_evidence']
        sample=replay[case['image_id']]
        if case['source']=='rules only':
            refs=sample['evidence']['altitude_reference_observations']
            values=list(refs.values())
            if sample['evidence']['altitude_observations']:
                result='Độ cao có mặt, ExifTool trả hai tham chiếu thuộc các hệ quy chiếu khác nhau.'
                cases['multiple_ref']+=1
            elif any(x==2.65 for x in values):
                result='ExifTool trả 2,65 và không có độ cao. Giữ lỗi kiểu dữ liệu và trạng thái thiếu ở mức thông tin.'
                cases['fractional_orphan']+=1
            else:
                result='Có mã 2 nhưng không có độ cao đi kèm. Ghi nhận cặp thiếu.'
                cases['code2_orphan']+=1
        else:
            significant=case['sensitivity'][0]
            result=f"Cột nhạy nhất khi thử thay bằng trung vị là {significant['feature']}. Khác biệt điều kiện chụp không được xác nhận độc lập."
        groups=sample['evidence']['categories']
        picture=rule['exif_identity']
        shoot=sorted((k.rsplit(':',1)[-1],v) for k,v in case['metadata'].items()
                     if k.startswith('EXIF:') and k.rsplit(':',1)[-1] in ('ISO','ExposureTime','FNumber','FocalLength','Orientation'))
        gps=sorted((k.rsplit(':',1)[-1],v) for k,v in case['metadata'].items()
                   if k.startswith('EXIF:GPS:') and k.rsplit(':',1)[-1] in ('GPSAltitude','GPSAltitudeRef'))
        top=case['sensitivity'][:3]
        top_text=', '.join(f"{s['feature']} ({s['score_drop']:+.5f})" for s in top)
        rule_names=', '.join(rule['hard']+rule['contextual']) or '—'
        tabs.append([case['image_id'],{'IF only':'Chỉ IF','rules only':'Chỉ luật','both':'Cả hai'}[case['source']],
                     rule_names,number(case['score'],False),number(case['threshold'],False),
                     '/'.join((picture['Make'],picture['Model'])),', '.join(f'{k}={v}' for k,v in shoot+gps) or '—',
                     top_text,result,'Cảnh báo' if sample['policy_decisions'][selected] else 'Thông tin/không cảnh báo'])
        case['selected_policy_evidence']=groups
        case['observed_cause']=result
        case['selected_alert']=bool(sample['policy_decisions'][selected])
    assert sum(info['counts'].values())==22
    info['counts'].setdefault('both',0)
    info['gps_cases']=dict(cases)
    write_json(OUT/'fp_audit.json',info)
    text=['# Kiểm toán 22 báo động nhầm của V3.1','',
          f"{info['counts']['IF only']} chỉ do Isolation Forest, {info['counts']['rules only']} chỉ do luật metadata, {info['counts']['both']} do cả hai.",
          '',
          f"Trong 15 ảnh chỉ kích hoạt luật GPS, có {cases['code2_orphan']} ảnh mang mã 2 nhưng thiếu độ cao, {cases['fractional_orphan']} ảnh có giá trị 2,65 và thiếu độ cao, và {cases['multiple_ref']} ảnh có độ cao cùng nhiều khai báo tham chiếu. ExifTool hỗ trợ các mã 0 và 1 cho tham chiếu ellipsoid trong Exif 3.0, 2 và 3 cho tham chiếu mực biển. Mã 2 tự nó không đủ để kết luận lỗi. Giá trị 2,65 vẫn là bất thường kiểu dữ liệu. [Định nghĩa GPSAltitudeRef của ExifTool]({STANDARD})",
          '',
          'Bảy ca chỉ do IF có điểm vượt ngưỡng niêm phong. Phép thử thay từng cột bằng trung vị Train độc lập trong bộ nhớ xác định cột có ảnh hưởng tới điểm ở vector cụ thể. Dấu cộng nghĩa là điểm giảm khi thay cột. Dữ liệu gồm ảnh VISION tham chiếu theo thiết kế, có thể mang sai khác metadata thật. Thông số chụp trong bảng là giá trị ExifTool quan sát. Chúng không xác nhận điều kiện thực tế hoặc lịch sử xử lý.',
          '',*table(['Ảnh','Nguồn','Luật cũ','Điểm IF','Ngưỡng','Thiết bị','Metadata quan sát','Ba cột nhạy nhất','Giải thích dựa trên bằng chứng','Quyết định mới'],tabs),
          '[22 ảnh, EXIF, SHA-256 và độ nhạy của mọi cột](fp_audit.json)','']
    (OUT/'FP_AUDIT_REPORT.md').write_text('\n'.join(text),encoding='utf-8')
    return info['counts'],cases

def main():
    seal=load(SEAL)
    regress=load(OUT/'regression_97_3.json')
    ablation=load(OUT/'validation_ablation.json')
    collector=load(OUT/'collection.json')
    final=load(OUT/'independent_results.json',None)
    counts,causes=audit_report(regress)
    test=open(OUT/'pytest.txt',encoding='utf-16').read()
    passed=re.search(r'\d+ passed in [\d.]+s',test).group()
    assert snapshot()==load(OUT/'preserved_v31.json')
    assert sha256_file(RULE_SOURCE)==seal['schema_sha256']
    assert sha256_file(MODEL)==seal['model_sha256']
    proof={'sealed_legacy_files':145,'sealed_v3_source_files':56,'preserved_hashes':len(snapshot()),
           'model_sha256':seal['model_sha256'],'rules_sha256':seal['schema_sha256'],
           'validation':ablation['sha256'],'regression':regress['sha256']}
    procedure=[
      'Độ cao thiếu một phần tử đi cùng mã tham chiếu được báo thiếu. Mã ngoài kiểu hoặc miền vẫn ghi là lỗi. Mã tham chiếu 0–3 được nhận diện theo tài liệu ExifTool. Các khai báo trùng giữ nguyên từng quan sát. Chỉ lỗi liên quan phép đo có đủ dữ liệu, hoặc tọa độ sai miền/dấu, được nâng lên lỗi cấu trúc.',
      'Độ cao cực đoan có tọa độ và tham chiếu khả dụng, hai dấu thời gian đối chứng cùng mâu thuẫn với thời điểm chụp, và cặp thiết bị mâu thuẫn với ít nhất năm họ Train là tín hiệu rà soát có căn cứ. Giá trị hiếm đứng riêng, dấu hiệu thiếu và lịch sử chỉnh sửa tự khai vẫn được hiển thị ở nhóm phù hợp. Lịch sử tự khai không xác nhận ảnh đã được xử lý hợp pháp.',
      'Nếu phương án phân cấp được chọn, lỗi cấu trúc, dấu hiệu có căn cứ hoặc điểm IF vượt ngưỡng sẽ tạo cảnh báo. Các dấu hiệu còn lại được lưu để rà soát. Quyết định bằng luật và điểm thống kê được xuất riêng. ROC-AUC xếp các quyết định cố định của luật ở hai đầu và dùng điểm IF ở phần còn lại. Những ca có cùng quyết định cố định được đồng hạng.',
    ]
    conclusion=(f"Đã xác minh {collector['eligible_families']} họ mới. Bộ hồi quy 97/3 có TP {regress['selected_metrics']['tp']}, TN {regress['selected_metrics']['tn']}, FP {regress['selected_metrics']['fp']} và FN {regress['selected_metrics']['fn']}. Chỉ các kết quả trên tập mới được dùng để đánh giá khả năng tổng quát.")
    known=regress['selected_metrics']
    goals=(known['tp']==3 and known['fn']==0 and known['fp']<=10 and known['tn']>=87 and
           known['precision']>=.2308 and known['recall']==1 and known['f1']>=.375 and known['accuracy']>=.90)
    summary=f"Validation chọn {NAMES[seal['policy']]} tại ngưỡng {seal['threshold']:.12f}, Recall {number(seal['validation_metrics']['recall'])} và FPR {number(seal['validation_metrics']['fpr'])}."
    final_rows=[]
    independent='Chưa có kết quả độc lập.'
    if final:
        manifest=load(OUT/'independent_manifest.json')
        freeze=load(OUT/'independent_freeze.json')
        assert freeze['manifest_sha256']==sha256_file(OUT/'independent_manifest.json')
        assert freeze['model_and_threshold_sha256']==sha256_file(SEAL)
        ops=Counter(x['scenario'] for x in manifest if x['label']=='benign_processed')
        assert len(ops)>=3
        final_rows=metrics(final['metrics'])
        selected=final['selected_metrics']
        previous=final['metrics']['published']
        independent=(f"Tập mới có {len(manifest)} JPEG từ {len({x['family_id'] for x in manifest})} họ. "
                     f"Cách xử lý hợp pháp gồm {', '.join(f'{key} ({value})' for key,value in sorted(ops.items()))}. "
                     f"Phương án mới có Recall {number(selected['recall'])} và FPR {number(selected['fpr'])}, "
                     f"so với {number(previous['recall'])} và {number(previous['fpr'])} của V3.1 đã công bố.")
        selected_name=final['selected']
        edits={row['image_id']:row for row in manifest}
        slices=defaultdict(Counter)
        for row in final['per_image']:
            original=edits[row['image_id']]
            scope=(original['label'],original.get('scenario') or 'native')
            sums=slices[scope]
            sums['n']+=1
            sums['published_alerts']+=row['policy_decisions']['published']
            sums['new_alerts']+=row['policy_decisions'][selected_name]
        final_slices=[[label,scenario,r['n'],r['published_alerts'],r['new_alerts']]
                      for (label,scenario),r in sorted(slices.items())]
        write_json(OUT/'independent_by_scenario.json',{'columns':['class','scenario','n','published_alerts','new_alerts'],
                                                       'rows':final_slices})
        families=defaultdict(list)
        for row in final['per_image']:
            families[row['family_id']].append(row)
        changes=[]
        for members in families.values():
            assert Counter(row['label'] for row in members)=={0:2,1:1}
            differences={label:sum(row['policy_decisions'][selected_name]-row['policy_decisions']['published']
                                  for row in members if row['label']==label)/(2 if label==0 else 1)
                         for label in (0,1)}
            changes.append((differences[0],differences[1]))
        changes=np.asarray(changes)
        generator=np.random.default_rng(42)
        draws=generator.integers(len(changes),size=(5000,len(changes)))
        boot=changes[draws].mean(axis=1)
        low,high=np.quantile(boot,[.025,.975],axis=0)
        ci={name:{'change':float(changes[:,i].mean()),'CI95':[float(low[i]),float(high[i])]}
            for i,name in enumerate(('fpr','recall'))}
        write_json(OUT/'paired_family_intervals.json',{'unit':'family','draws':5000,'seed':42,'differences_new_minus_published':ci})
        def signed(v):
            return f'{v*100:+.1f}'.replace('.',',')
        interval_text=('Khoảng bootstrap ghép cặp theo họ 95% cho chênh lệch mới trừ bản công bố là '
                       f"{signed(low[0])} đến {signed(high[0])} điểm phần trăm với FPR và "
                       f"{signed(low[1])} đến {signed(high[1])} điểm phần trăm với Recall. "
                       'Đây là khoảng mô tả độ bất định trên 20 họ.')
        proof['independent']=final['sha256']
    assert all(r['before']==r['after'] for k in ('validation','regression','independent') for r in proof.get(k,[]))
    write_json(OUT/'integrity.json',proof)
    groups={'regression':regress,**({'independent':final} if final else {})}
    write_json(OUT/'confusion_matrices.json',{'order':{'rows':'truth [0,1]','columns':'prediction [0,1]'},
        **{group:{method:[[m['tn'],m['fp']],[m['fn'],m['tp']]] for method,m in values['metrics'].items()}
           for group,values in groups.items()}})
    doc=['# Forensic_LTKB V3.1 · Tối ưu báo động giả','',conclusion,'',summary,'',
         '## Kiểm toán nguồn báo động','',
         f"Có {counts['IF only']} ảnh chỉ do IF, {counts['rules only']} ảnh chỉ do luật và {counts['both']} ảnh do cả hai. [Báo cáo chi tiết 22 ảnh](FP_AUDIT_REPORT.md)",
         '', '## Luật và cách kết hợp','',*sum(([p,''] for p in procedure),[]),
         f'[Định nghĩa GPSAltitudeRef của ExifTool]({STANDARD})','',
         '## Ablation trên Validation','',
         *table(['Phương pháp','Recall tại ngưỡng cũ','FPR tại ngưỡng cũ','Recall sau chọn ngưỡng','FPR sau chọn ngưỡng'],
          [[NAMES[k],number(v['published_threshold_metrics']['recall']),number(v['published_threshold_metrics']['fpr']),
            number(v['constrained_validation']['metrics']['recall']) if v['constrained_validation'] else '—',
            number(v['constrained_validation']['metrics']['fpr']) if v['constrained_validation'] else '—']
           for k,v in ablation['methods'].items()]),
         '## Hồi quy 97/3','',
         'Kết quả đạt mọi mốc hồi quy tham khảo.' if goals else 'Kết quả chưa đạt đồng thời các mốc hồi quy tham khảo.',
         '',*table(TITLE,metrics(regress['metrics'])),'Chỉ có ba mẫu dương. Hồi quy không chứng minh khả năng phát hiện tổng quát.','',
         '## Đánh giá độc lập','',independent,'']
    if final_rows:
        doc+=table(TITLE,final_rows)
        doc+=[interval_text,'','[Khoảng tin cậy theo họ](paired_family_intervals.json)','']
        doc+=table(['Nhãn','Kịch bản','Số JPEG','V3.1 đã công bố cảnh báo','Phương án mới cảnh báo'],final_slices)
        doc+=['Họ ảnh là đơn vị độc lập. Các JPEG dẫn xuất cùng họ có liên hệ thống kê. Các dạng xử lý hợp pháp được kiểm chứng trong phạm vi thí nghiệm này.','',
              '[Manifest](independent_manifest.json) · [Biên nhận](independent_freeze.json) · [Dự đoán từng ảnh](independent_results.json) · [Theo kịch bản](independent_by_scenario.json)','']
    doc+=['## Bảo toàn và vận hành','',
          f"Pytest {passed}. SHA-256 đối chiếu 145 tệp niêm phong, 56 tệp mã nguồn V3, mô hình V3.1 và {proof['preserved_hashes']} đường dẫn đối chiếu của V1–V3.1. V3.1-FP là phương án tùy chọn. Chương trình hiện dùng IF-V2 theo mặc định. Việc thay mặc định cần thêm kiểm chứng sàng lọc độc lập ở tỷ lệ ngoại lệ thấp.",
          '', '[Luật và ngưỡng đã niêm phong](policy_freeze.json) · [Ablation](validation_ablation.json) · [Hồi quy](regression_97_3.json) · [Ma trận nhầm lẫn](confusion_matrices.json) · [SHA-256](integrity.json) · [Pytest](pytest.txt) · [JSON](report.json) · [PDF](report.pdf) · [Phân tích JPEG bằng CLI](../../run_v3_1_fp.bat)','']
    (OUT/'V3_1_FP_FINAL_REPORT.md').write_text('\n'.join(doc),encoding='utf-8')
    write_json(OUT/'report.json',{'status':'COMPLETED' if final else 'PARTIAL','title':'Forensic_LTKB V3.1 · Giảm báo động giả',
        'intro':conclusion,'cohort':independent,'promotion':'IF-V2 là cấu hình mặc định. V3.1-FP chạy tùy chọn.',
        'methods':procedure,'timestamp':summary,'independent_table':final_rows,'regression_100_table':metrics(regress['metrics']),
        'headers':TITLE,'pytest':passed,'goals_97_3_met':goals,'fp_counts':counts,'gps_fp':causes,
        'independent_metrics':final['metrics'] if final else None,'regression_metrics':regress['metrics']})
    print(summary)
    print(independent)


if __name__=='__main__':
    main()



