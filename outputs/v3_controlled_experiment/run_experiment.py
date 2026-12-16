"""Freeze and score the supplemental V3 experiment using the preregistered protocol."""
from collections import Counter, defaultdict, deque
from datetime import datetime, timedelta
from hashlib import sha256
from math import isfinite, isclose
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from zoneinfo import ZoneInfo

from PIL import Image
from sklearn.metrics import (accuracy_score, balanced_accuracy_score, confusion_matrix,
                             f1_score, precision_score, recall_score, roc_auc_score)
from scipy.stats import binomtest

from audit_candidates import OUT, ROOT, load, protected_hashes, sha256_file, write_json
from core.dataset_variants import check_file, write_tags
from core.exiftool import executable_path
from core.tool_artifacts import deltas, classify_deltas
from main import active_model, analyze_images

TIME = 'EXIF:ExifIFD:DateTimeOriginal'
CREATE = 'EXIF:ExifIFD:CreateDate'
MAKE = 'EXIF:IFD0:Make'
MODEL = 'EXIF:IFD0:Model'
ALT = 'EXIF:GPS:GPSAltitude'
ALTREF = 'EXIF:GPS:GPSAltitudeRef'
COORDINATES = ('EXIF:GPS:GPSLatitude', 'EXIF:GPS:GPSLongitude',
               'EXIF:GPS:GPSLatitudeRef', 'EXIF:GPS:GPSLongitudeRef')
SCENARIOS = ('TIME','GPS','DEVICE')
MANIFEST = OUT/'manifest.json'
SEAL = OUT/'freeze_receipt.json'


def now():
    return datetime.now(ZoneInfo('Asia/Ho_Chi_Minh')).isoformat()


def round_robin(rows):
    bins=defaultdict(deque)
    for row in sorted(rows,key=lambda r:r['image_id']):
        bins[row['device_id']].append(row)
    while bins:
        for key in sorted(tuple(bins)):
            yield bins[key].popleft()
            if not bins[key]:
                del bins[key]


def finite(value):
    try:
        x=float(value)
        return x if isfinite(x) else None
    except (ValueError,TypeError):
        return None


def gps_value(raw, tag):
    primary=f'EXIF:GPS:{tag}'
    return raw.get(primary,raw.get(f'EXIF:GPS:Copy1:{tag}'))


def action(scenario, raw):
    if scenario=='TIME':
        if raw.get(TIME) != raw.get(CREATE) or not raw.get(TIME):
            return []
        try:
            value=datetime.strptime(raw[TIME],'%Y:%m:%d %H:%M:%S')+timedelta(days=30)
        except (TypeError,ValueError,OverflowError):
            return []
        return [('ExifIFD:DateTimeOriginal',value.strftime('%Y:%m:%d %H:%M:%S'))]
    if scenario=='GPS':
        point=(finite(gps_value(raw,'GPSLatitude')),finite(gps_value(raw,'GPSLongitude')))
        altitude=finite(gps_value(raw,'GPSAltitude'))
        if (None in point or not -90<=point[0]<=90 or not -180<=point[1]<=180
                or altitude is None or not abs(altitude)<2000):
            return []
        return [('GPS:GPSAltitude','25000'),('GPS:GPSAltitudeRef#','0')]
    if scenario=='DEVICE':
        if not raw.get(MAKE) or not raw.get(MODEL) or str(raw[MAKE]).strip().casefold() in {'canon','apple'}:
            return []
        return [('IFD0:Make','Canon')]
    raise ValueError(f'Unknown scenario {scenario}')


def image_payload(path):
    with Image.open(path,formats=['JPEG']) as image:
        return (image.size,image.mode,sha256(image.tobytes()).hexdigest())


def metadata_verified(scenario, before, after, actions):
    if scenario=='TIME':
        return after.get(TIME)==actions[0][1] and after.get(CREATE)==before[CREATE]
    if scenario=='GPS':
        return (finite(gps_value(after,'GPSAltitude'))==25000 and finite(gps_value(after,'GPSAltitudeRef'))==0
                and all(gps_value(before,k.rsplit(':',1)[-1])==gps_value(after,k.rsplit(':',1)[-1]) for k in COORDINATES))
    return after.get(MAKE)=='Canon' and after.get(MODEL)==before[MODEL]


def intervention(parent, scenario, before, args, executable):
    source=(ROOT/parent['relative_path']).resolve()
    assert source.is_relative_to(ROOT/'dataset')
    digest=parent['sha256']
    assert sha256_file(source)==digest
    identity=f"{parent['image_id']}__CONTROLLED_{scenario}"
    target_dir=OUT/'interventions'
    target_dir.mkdir(exist_ok=True)
    target=target_dir/f'{identity}.jpg'
    # Stage writes in an isolated directory and publish only after checking the intervention.
    with TemporaryDirectory(dir=target_dir) as temporary:
        temporary_copy=Path(temporary)/target.name
        copyfile(source,temporary_copy)
        assert sha256_file(temporary_copy)==digest
        warnings=write_tags(executable,temporary_copy,[f'-{key}={value}' for key,value in args])
        after, checks=check_file(temporary_copy,executable)
        if not metadata_verified(scenario,before,after,args):
            raise ValueError(f'Prespecified intervention failed for {identity}')
        if image_payload(source)!=image_payload(temporary_copy):
            raise ValueError(f'Image payload changed for metadata-only case {identity}')
        after_digest=sha256_file(temporary_copy)
        assert after_digest!=digest and sha256_file(source)==digest
        if target.exists():
            assert sha256_file(target)==after_digest
        else:
            temporary_copy.replace(target)
    targets={'TIME':{TIME},'GPS':{ALT,ALTREF,'EXIF:GPS:Copy1:GPSAltitude','EXIF:GPS:Copy1:GPSAltitudeRef'},'DEVICE':{MAKE}}[scenario]
    context=classify_deltas(before,after)
    changes={key:dict(value,category='intended' if key in targets else value['category'])
             for key,value in context.items()}
    return {**parent,'image_id':identity,'parent_id':parent['image_id'],'label':1,'scenario':scenario,
            'current_sha256':after_digest,'source_relative_path':parent['relative_path'],
            'relative_path':target.relative_to(ROOT).as_posix(),
            'source_sha256':digest,'intervention':{'commands':args,'before':{k:before.get(k) for k in sorted(targets)},
              'after':{k:after.get(k) for k in sorted(targets)},'all_deltas':changes,
              'unrequested_embedded':[k for k,v in changes.items() if v['category']=='unrequested_embedded'],
              'pixel_payload_unchanged':True,'exiftool_warnings':warnings,'post_edit_checks':checks}}


def freeze():
    if SEAL.exists():
        manifest=load(MANIFEST)
        seal=load(SEAL)
        assert manifest['frozen'] and sha256_file(MANIFEST)==seal['manifest_sha256']
        assert sha256_file(OUT/'protocol.json')==seal['protocol_sha256']
        assert sha256_file(OUT/'eligibility_audit.json')==seal['eligibility_sha256']
        return manifest,seal
    if load(MANIFEST).get('frozen'):
        raise RuntimeError('A frozen manifest exists without its receipt')
    if load(OUT/'collection.json')['status']!='complete':
        raise RuntimeError('Collection has not closed the eligibility gate')
    audit=load(OUT/'eligibility_audit.json')
    protocol=OUT/'protocol.json'
    if audit['eligible_families']<100 or sha256_file(protocol)!=audit['protocol_sha256']:
        raise RuntimeError('Insufficient independent families or protocol mismatch')
    exe=executable_path()
    eligible=list(round_robin(r for rows in audit['eligible'].values() for r in rows))
    available={}
    used=set()
    positive=[]
    for scenario in SCENARIOS:
        for parent in eligible:
            family=parent['family_id']
            if family in used:
                continue
            key=parent['image_id']
            if key not in available:
                available[key]=check_file(ROOT/parent['relative_path'],exe,parent['sha256'])[0]
            commands=action(scenario,available[key])
            if commands:
                positive.append(intervention(parent,scenario,available[key],commands,exe))
                used.add(family)
                break
        else:
            raise RuntimeError(f'No eligible case for preregistered {scenario}')
    refs=[]
    for parent in eligible:
        family=parent['family_id']
        if family in used:
            continue
        used.add(family)
        refs.append({**parent,'label':0,'scenario':None,'source_relative_path':parent['relative_path'],
                     'source_sha256':parent['sha256'],'current_sha256':parent['sha256']})
        if len(refs)==97:
            break
    entries=refs+positive
    assert Counter(r['label'] for r in entries)=={0:97,1:3}
    for field in ('image_id','family_id','current_sha256','source_sha256','relative_path'):
        assert len({r[field] for r in entries})==100,field
    manifest={'status':'FROZEN','frozen':True,'experiment':'V3-controlled-metadata-outlier',
              'frozen_at':now(),'counts':{'reference':97,'controlled_outlier':3,'families':100},
              'protocol_sha256':sha256_file(protocol),'eligibility_sha256':sha256_file(OUT/'eligibility_audit.json'),
              'selection_used_anomaly_scores':False,'rows':entries}
    write_json(MANIFEST,manifest)
    seal={'manifest_sha256':sha256_file(MANIFEST),'protocol_sha256':manifest['protocol_sha256'],
          'eligibility_sha256':manifest['eligibility_sha256'],'frozen_at':manifest['frozen_at'],
          'labels_and_rows_were_sealed_before_scoring':True}
    write_json(SEAL,seal)
    return manifest,seal


def score(manifest,seal):
    protected=protected_hashes()
    assert sha256_file(MANIFEST)==seal['manifest_sha256']
    assert load(SEAL)==seal
    assert sha256_file(OUT/'protocol.json')==seal['protocol_sha256']
    rows=manifest['rows']
    originals={row['source_relative_path']:sha256_file(ROOT/row['source_relative_path']) for row in rows}
    for row in rows:
        assert originals[row['source_relative_path']]==row['source_sha256']
        assert sha256_file(ROOT/row['relative_path'])==row['current_sha256']
    # This is the first model load in the experiment, after verifying the persisted seal.
    started=now()
    bundle=active_model('IF-V3')
    description=load(ROOT/'models/v3/IF-V3.json')
    assert bundle['name']=='IF-V3' and len(bundle['preprocessor']['order'])==12
    assert bundle['preprocessor']['order']==description['preprocessor']['order']
    assert bundle['threshold']==description['threshold']
    assert bundle['reference_profile'] and bundle['v3']
    analysis=analyze_images([ROOT/row['relative_path'] for row in rows],bundle)
    assert len(analysis['results'])==len(rows)==100
    predictions=[]
    hashes=[]
    for record,row in zip(analysis['results'],rows):
        path=Path(record['file']).resolve()
        assert path==(ROOT/row['relative_path']).resolve()
        if record['status']!='success' or record['integrity']!='PASS':
            raise RuntimeError(f"Evaluation error for sealed row {row['image_id']}: {record['errors']}")
        assert record['sha256_before']==record['sha256_after']==row['current_sha256']
        model=record['model']
        assert model['count']==12 and model['threshold']==bundle['threshold']
        assert model['outlier']==(model['anomaly_score']>=model['threshold'])
        del model['train_scores']
        base={k:row[k] for k in ('image_id','family_id','parent_id','label','scenario','device_id','relative_path')}
        predictions.append({**base,'predicted_label':int(model['outlier']),'anomaly_score':model['anomaly_score'],
                            'analysis':record})
        hashes.append({**base,'sha256_before':record['sha256_before'],'sha256_after':record['sha256_after'],
                       'source_sha256_before':row['source_sha256'],
                       'source_sha256_after':sha256_file(ROOT/row['source_relative_path'])})
    assert protected_hashes()==protected
    assert sha256_file(MANIFEST)==seal['manifest_sha256'] and load(SEAL)==seal
    assert all(r['source_sha256_before']==r['source_sha256_after'] for r in hashes)
    y=[r['label'] for r in predictions]
    p=[r['predicted_label'] for r in predictions]
    scores=[r['anomaly_score'] for r in predictions]
    tn,fp,fn,tp=confusion_matrix(y,p,labels=[0,1]).ravel().tolist()
    metrics={'tp':tp,'tn':tn,'fp':fp,'fn':fn,'precision':precision_score(y,p,zero_division=0),
             'recall':recall_score(y,p),'f1':f1_score(y,p,zero_division=0),'accuracy':accuracy_score(y,p),
             'fpr':fp/(tn+fp),'balanced_accuracy':balanced_accuracy_score(y,p),'roc_auc':roc_auc_score(y,scores)}
    recall_ci=binomtest(tp,tp+fn).proportion_ci(confidence_level=.95,method='exact')
    write_json(OUT/'predictions.json',{'manifest_sha256':seal['manifest_sha256'],'inference_started':started,
               'threshold':bundle['threshold'],'columns':bundle['preprocessor']['order'],'predictions':predictions})
    write_json(OUT/'analysis_sha256.json',{'integrity':'PASS','manifest_sha256':seal['manifest_sha256'],
                'photos_checked':len(hashes),'checks':hashes,'sealed_original_artifacts':protected,
                'historical_sealed_files':145,'historical_source_files':56})
    write_json(OUT/'confusion_matrix.json',{'status':'COMPUTED','order':{'rows':'truth [0,1]','columns':'prediction [0,1]'},
               'controlled_v3':[[tn,fp],[fn,tp]],'historical_demo':[[87,10],[0,3]],'final_test_v3':[[30,10],[8,12]]})
    evaluation={'status':'COMPUTED','n':len(rows),'metrics':metrics,
                'recall_binomial_interval_95':[recall_ci.low,recall_ci.high],
                'threshold':bundle['threshold'],'model_sha256':sha256_file(ROOT/'models/v3/IF-V3.joblib'),
                'manifest_sha256':seal['manifest_sha256'],'columns':bundle['preprocessor']['order'],
                'predictions_sha256':sha256_file(OUT/'predictions.json'),
                'by_scenario':{r['scenario']:{'image_id':r['image_id'],'score':r['anomaly_score'],
                                              'predicted_label':r['predicted_label']} for r in predictions if r['label']}}
    write_json(OUT/'evaluation.json',evaluation)
    print(metrics)


if __name__=='__main__':
    score(*freeze())

