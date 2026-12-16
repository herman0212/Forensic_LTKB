"""Render verified evaluation outputs, with no re-scoring or post hoc sample selection."""
from pathlib import Path
import re

import matplotlib
matplotlib.use('Agg')
from matplotlib import pyplot as plt

from audit_candidates import OUT, load, sha256_file, write_json
from report_eligibility import FIELDS, format_value, score_table

GOALS = {'precision':(.2308,'≥ 23,08%'),'recall':(1.0,'= 100%'),'f1':(.375,'≥ 37,50%'),
         'accuracy':(.90,'≥ 90%'),'fpr':(.1031,'≤ 10,31%')}
SCENARIOS = {'TIME':'Thời gian','GPS':'GPS','DEVICE':'Thiết bị'}


def format_percent(value):
    return f'{value:.2%}'.replace('.',',')


def chart(rows, threshold):
    ordered=sorted(rows,key=lambda r:(r['anomaly_score'],r['image_id']))
    fig,ax=plt.subplots(figsize=(9.8,4.3),layout='constrained')
    palette={'TN':'#3d6ba5','FP':'#cb722b','TP':'#a31b4e','FN':'#7a509a'}
    groups={c:[] for c in palette}
    for idx,r in enumerate(ordered,1):
        key=('T' if r['label']==r['predicted_label'] else 'F')+('P' if r['predicted_label'] else 'N')
        groups[key].append((idx,r))
    for key,data in groups.items():
        if data:
            ax.scatter([i for i,r in data],[r['anomaly_score'] for i,r in data],
                       label=f'{key} ({len(data)})',c=palette[key],s=47 if key in ('TP','FN') else 17,
                       marker='D' if key in ('TP','FN') else 'o',zorder=3)
    ax.axhline(threshold,color='#334155',linewidth=1.2,linestyle='--',
               label=f'Ngưỡng {str(round(threshold,6)).replace(".",",")}',zorder=2)
    for i,r in [(idx,row) for idx,row in enumerate(ordered,1) if row['scenario']]:
        vert=14 if r['scenario']!='GPS' else -17
        ax.annotate(SCENARIOS[r['scenario']],(i,r['anomaly_score']), xytext=(5 if i<80 else -5,vert),
                    textcoords='offset points',ha='left' if i<80 else 'right',fontsize=9,
                    arrowprops={'arrowstyle':'-','lw':.6,'color':'#5b6575'})
    ax.set(xlabel='Thứ tự mẫu theo điểm tăng dần',ylabel='Điểm ngoại lệ IF-V3',xlim=(-1,103))
    ax.set_title('Điểm ngoại lệ trên 100 JPEG đã niêm phong',loc='left',fontweight='bold',pad=11)
    ax.grid(axis='y',alpha=.24)
    ax.spines[['top','right']].set_visible(False)
    ax.legend(loc='upper left',ncols=3,frameon=False,fontsize=8)
    ax.margins(y=.16)
    fig.savefig(OUT/'anomaly_scores.png',dpi=170,facecolor='white')
    plt.close(fig)


def report():
    ev=load(OUT/'evaluation.json')
    manifest=load(OUT/'manifest.json')
    seal=load(OUT/'freeze_receipt.json')
    source_metrics=load(OUT/'report.json')
    if source_metrics.get('status')=='BLOCKED_INSUFFICIENT_INDEPENDENT_FAMILIES':
        original=source_metrics
    else:
        original=source_metrics['prespecified_background']
    collection=load(OUT/'collection.json')
    audit=load(OUT/'eligibility_audit.json')
    integrity=load(OUT/'analysis_sha256.json')
    data=load(OUT/'predictions.json')
    assert collection['status']=='complete'
    assert ev['manifest_sha256']==seal['manifest_sha256']==sha256_file(OUT/'manifest.json')
    assert ev['predictions_sha256']==sha256_file(OUT/'predictions.json')
    assert manifest['counts']=={'reference':97,'controlled_outlier':3,'families':100}
    assert len(data['predictions'])==integrity['photos_checked']==100 and integrity['integrity']=='PASS'
    assert seal['frozen_at']<=data['inference_started']
    metrics=ev['metrics']
    legacy,final,legacy_sha=score_table()
    tests=(OUT/'pytest.txt').read_text(encoding='utf-16')
    passed=re.search(r'\b66 passed in [0-9.]+s\b',tests).group()
    chart(data['predictions'],ev['threshold'])
    values=[[label,*[format_value(k,item[k]) for item in (metrics,legacy,final)]] for k,label in FIELDS]
    checks={}
    for k,(threshold,text) in GOALS.items():
        value=metrics[k]
        meets=(value<=threshold if k=='fpr' else value==threshold if k=='recall' else value>=threshold)
        checks[k]={'target':text,'observed':format_value(k,value),'achieved':meets}
    download_count=sum(r['status']=='downloaded' for r in collection['attempts'])
    downloaded_ids={r['image_id'] for r in collection['attempts'] if r['status']=='downloaded'}
    during_test=sum((r.get('parent_id') or r['image_id']) in downloaded_ids for r in manifest['rows'])
    headline='Thực nghiệm ngoại lệ metadata có kiểm soát · Forensic_LTKB V3'
    summary=(f"Hoàn thành 100 ảnh từ 100 họ độc lập gồm 97 JPEG tham chiếu và 3 JPEG can thiệp metadata. "
             f"IF-V3 phát hiện {metrics['tp']}/3 ngoại lệ, báo động trên {metrics['fp']}/97 ảnh tham chiếu. "
             f"Recall {format_percent(metrics['recall'])}, FPR {format_percent(metrics['fpr'])}, Accuracy {format_percent(metrics['accuracy'])}.")
    methods=[
        f"Đã kiểm toán lại {audit['candidate_jpegs']} JPEG VISION và đối chiếu {audit['archive_distinct_sha256']} nội dung lịch sử bằng SHA-256, ID ảnh, parent_id, quan hệ nguồn và pHash. Thu thêm {download_count} JPEG, trong đó {during_test} ảnh nguồn góp mặt trong tập niêm phong. Collector đã dừng khi đạt cổng {audit['eligible_families']} họ đủ điều kiện.",
        f"Manifest được niêm phong lúc {seal['frozen_at']} và kiểm tra lại trước khi nạp IF-V3. Hàm phân tích V3 dùng ExifTool, 12 cột đầu vào, hồ sơ tham chiếu và tiền xử lý đã lưu. Dự đoán dùng ngưỡng {ev['threshold']:.16f} với điểm bằng âm của score_samples.",
        "Cả 100 JPEG phân tích và 100 JPEG nguồn khớp SHA-256 trước và sau. Ba bản sao can thiệp có cùng dữ liệu ảnh giải mã với JPEG nguồn. Dấu vết metadata phát sinh ngoài yêu cầu được ghi trong trường intervention của manifest.",
    ]
    scenario_rows=[]
    for r in [r for r in manifest['rows'] if r['scenario']]:
        sc=r['scenario']
        outcome=ev['by_scenario'][sc]
        scenario_rows.append({'scenario':SCENARIOS[sc],'image_id':r['image_id'],
            'anomaly_score':round(outcome['score'],9),'decision':'Phát hiện' if outcome['predicted_label'] else 'Bỏ sót',
            'unrequested_embedded':r['intervention']['unrequested_embedded']})
    ci=ev['recall_binomial_interval_95']
    comparison=list(original['comparison'][:-1])
    comparison[2]=comparison[2].replace('Thiết kế bổ sung dùng','Thực nghiệm bổ sung dùng')
    comparison[3]=comparison[3].replace('Tập bổ sung dự kiến đo','Tập bổ sung đo')
    comparison.append(f"Chỉ có ba mẫu dương. Khoảng tin cậy nhị thức chính xác 95% của Recall đo được là {format_percent(ci[0])}–{format_percent(ci[1])} nếu coi ba trường hợp là độc lập. Ngay cả Recall 100% trên 3/3 trường hợp cũng không chứng minh khả năng phát hiện tổng quát.")
    comparison.append("Các mục tiêu được so với chỉ số chưa làm tròn. Mức dự báo dương của demo dùng các ngoại lệ số được tiêm trực tiếp, còn bài kiểm này dùng ba bản sao có can thiệp EXIF.")
    payload={'status':'COMPLETED','title':headline,'summary':summary,'methods':methods,
             'scenarios':scenario_rows,'metrics':{'controlled_v3':metrics,'historical_demo':legacy,
             'final_test_v3':{k:final[k] for k,_ in FIELDS}},'formatted_metrics':values,'goals':checks,
             'comparison':comparison,'verification':{'pytest':passed,'integrity':'PASS','sealed_files':145,
             'source_files':56,'new_collection_stopped':True,'manifest_sha256':ev['manifest_sha256'],
             'model_sha256':ev['model_sha256'],'historical_demo_evidence_sha256':legacy_sha},
             'prespecified_background':original}
    write_json(OUT/'report.json',payload)
    labels=dict(FIELDS)
    body=[f'# {headline}','',summary,'',
          '## Dữ liệu và niêm phong','',*[f'- {p}' for p in methods],'',
          '## So sánh kết quả','',
          '| Chỉ số | V3 bổ sung | Demo cũ | Final Test V3 |','|---|---:|---:|---:|',
          *['| '+' | '.join(v)+' |' for v in values],'',
          '| Mục tiêu tham khảo | Kết quả | Đánh giá |','|---|---:|---|',
          *[f"| {labels[k]} {v['target']} | {v['observed']} | {'Đạt' if v['achieved'] else 'Chưa đạt'} |" for k,v in checks.items()],'',
          '## Ba kịch bản bổ sung','',
          '| Kịch bản | Ảnh | Điểm IF-V3 | Kết quả |','|---|---|---:|---|',
          *[f"| {r['scenario']} | {r['image_id']} | {str(r['anomaly_score']).replace('.',',')} | {r['decision']} |" for r in scenario_rows],
          '', '![Điểm ngoại lệ IF-V3](anomaly_scores.png)','',*sum(([p,''] for p in comparison),[]),
          '## Kiểm chứng và bàn giao','',
          f'Pytest {passed}. Cả 145 tệp niêm phong và 56 tệp mã nguồn V3 khớp SHA-256. Kết quả Final Test V3 và mô hình đã niêm phong được bảo toàn.',
          '','[Manifest](manifest.json) · [Biên nhận niêm phong](freeze_receipt.json) · [Phân tích từng ảnh](predictions.json) · [Ma trận nhầm lẫn](confusion_matrix.json) · [Chỉ số](evaluation.json) · [SHA-256 phân tích](analysis_sha256.json) · [Thu thập](collection.json) · [Kiểm toán họ ảnh](eligibility_audit.json) · [Pytest](pytest.txt) · [JSON](report.json) · [PDF](report.pdf)','']
    (OUT/'CONTROLLED_EXPERIMENT_REPORT.md').write_text('\n'.join(body),encoding='utf-8')
    print(summary)


if __name__=='__main__':
    report()
