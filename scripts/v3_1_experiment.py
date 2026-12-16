"""Train, freeze and compare V3.1 using only the prespecified data partitions."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
from math import isclose
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory

import numpy as np
from sklearn.metrics import (accuracy_score, balanced_accuracy_score, confusion_matrix, f1_score,
                             precision_score, recall_score, roc_auc_score)

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
sys.path.append(str(ROOT/'outputs/v3_controlled_experiment'))
from audit_candidates import protected_hashes
from run_experiment import SCENARIOS, action, metadata_verified, round_robin
from core.dataset_variants import DIFFICULTIES, SCENARIOS as ARCHIVE, build_variant, check_file, write_tags
from core.exiftool import executable_path,extract_metadata_batch,validate_readable_jpeg
from core.isolation_forest import calculate_anomaly_score, extract_v3_features, load_model, save_model, train_model
from core.sha256 import sha256_file
from core.tool_artifacts import deltas
from forensic_support.v3_1 import BASE, TIME, GPS, DEVICE, PROFILE, MISSING, fit_reference, transform, signals, scores, rule_flag
from main import active_model
from scripts.collect_vision import load
from scripts.survey_metadata import write_json

OUT=ROOT/'outputs/v3_1'
MODELS=ROOT/'models/v3_1'
MODEL=MODELS/'IF-V3.1.joblib'
DEV=ROOT/'outputs/v3/dataset/manifest.json'
PROTOCOL=OUT/'protocol.json'
CONTROLLED=ROOT/'outputs/v3_controlled_experiment/manifest.json'
V3FINAL=ROOT/'outputs/v3_acceptance/final_test/manifest.json'
BLOCKS={'base':BASE,'time':TIME,'gps':GPS,'device':DEVICE,'profile':PROFILE,'missing':MISSING}
MODES={'robust':'mad','iqr':'iqr','without_time':'mad','without_gps':'mad','without_device':'mad',
       'without_profile':'mad','without_missing':'mad'}


def now():
    return datetime.now(timezone.utc).isoformat()


def preserve():
    stable=protected_hashes()
    stable.update({p.relative_to(ROOT).as_posix():sha256_file(p) for p in
                   (CONTROLLED,DEV,ROOT/'outputs/v3_controlled_experiment/predictions.json',
                    ROOT/'outputs/v3_diagnosis/ROOT_CAUSE_REPORT.md',ROOT/'outputs/v3_diagnosis/audit_evidence.json',
                    ROOT/'models/v3/IF-V3.joblib')})
    records=load(ROOT/'outputs/v3_acceptance/completion_source_sha256.json')
    for name in ('README.md','run.bat','setup.bat','.gitignore'):
        records[name]=sha256_file(ROOT/name)
    for name,digest in records.items():
        source=ROOT/name
        target=OUT/'preservation/v3_source'/name
        assert sha256_file(source)==digest
        if not target.exists():
            target.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(source,target)
        assert sha256_file(target)==digest
    return {'source_snapshot':records,'archive_hashes':stable}


def read_images(rows):
    tool=executable_path()
    result=[]
    proof=[]
    for offset in range(0,len(rows),16):
        batch=rows[offset:offset+16]
        paths=[(ROOT/r['relative_path']).resolve() for r in batch]
        before=[sha256_file(p) for p in paths]
        for path,digest,row in zip(paths,before,batch):
            validate_readable_jpeg(path)
            assert digest==row['current_sha256']
        raw=extract_metadata_batch(paths,tool,120)
        for path,digest,row in zip(paths,before,batch):
            record=raw[path]
            end=sha256_file(path)
            assert record and not any(k.endswith(':Error') for k in record) and end==digest
            result.append(record)
            proof.append({'image_id':row['image_id'],'before':digest,'after':end})
    return result,proof


def label(row):
    value=row['label']
    return int(value in ('manipulated',1))


def measures(y,p,ranking):
    tn,fp,fn,tp=confusion_matrix(y,p,labels=[0,1]).ravel().tolist()
    return {'tp':tp,'tn':tn,'fp':fp,'fn':fn,'precision':precision_score(y,p,zero_division=0),
            'recall':recall_score(y,p,zero_division=0),'f1':f1_score(y,p,zero_division=0),
            'accuracy':accuracy_score(y,p),'balanced_accuracy':balanced_accuracy_score(y,p),
            'fpr':fp/(tn+fp),'roc_auc':roc_auc_score(y,ranking)}


def objective(result):
    return result['recall'],-result['fpr'],result['balanced_accuracy']


def threshold_search(y,score,flags):
    feasible=[]
    for cut in np.r_[np.unique(score),np.nextafter(max(score),np.inf)]:
        predicted=(score>=cut)|flags
        fp=int(np.sum((y==0)&predicted))
        if fp*10>np.sum(y==0):
            continue
        tp=int(np.sum((y==1)&predicted))
        feasible.append((tp,-fp,float(cut)))
    if not feasible:
        return None
    cut=max(feasible)[2]
    return {'threshold':cut,'metrics':measures(y,(score>=cut)|flags,score+flags.astype(float))}


def cross_fitted(ref, families, mode):
    folds=[int(hashlib.sha256(k.encode()).hexdigest(),16)%5 for k in families]
    matrix=[None]*len(ref)
    for fold in sorted(set(folds)):
        fitting=[i for i,f in enumerate(folds) if f!=fold]
        profile=fit_reference([ref[i][0] for i in fitting],[families[i] for i in fitting])
        for i,index in enumerate(folds):
            if index==fold:
                matrix[i]=transform(*ref[i],profile,mode)[0]
    return matrix


def explain_false_positives():
    archive=load(ROOT/'outputs/v3_diagnosis/audit_evidence.json')
    saved=active_model('IF-V3')
    names=saved['preprocessor']['order']
    medians={r['name']:r['median'] for r in saved['preprocessor']['schema']}
    results=[]
    for entry in archive['references']:
        if not entry['predicted']:
            continue
        baseline=[entry['model_vector'][k] for k in names]
        perturbed=[]
        for index,k in enumerate(names):
            trial=baseline.copy()
            trial[index]=medians[k]
            perturbed.append(trial)
        values=(-saved['estimator'].score_samples(perturbed)).tolist()
        effects={name:actual-entry['score'] for name,actual in zip(names,values)}
        observed={k:v for k,v in effects.items() if k not in entry['missing']}
        results.append({'image_id':entry['id'],'device':entry['device_id'],'missing':entry['missing'],
                        'original_score':entry['score'],'effect_of_one_train_median_substitution':effects,
                        'largest_observed_drop':min(observed,key=observed.get),
                        'device_context':entry['source_model'],'verified_capture_cause':None})
    write_json(OUT/'fp_column_sensitivity.json',{'cases':results,'method':'Replace one coordinate in memory with its frozen Train median. Diagnostic only. No causal attribution of shooting conditions.'})


def train():
    if (MODELS/'freeze.json').exists():
        raise ValueError('A V3.1 model is already frozen')
    archived=preserve()
    rows=load(DEV)
    tr=[r for r in rows if r['split']=='train' and r['label']=='original']
    va=[r for r in rows if r['split']=='validation']
    families=[r['family_id'] for r in tr]
    assert not set(families)&{r['family_id'] for r in va}
    tr_raw,tr_sha=read_images(tr)
    va_raw,va_sha=read_images(va)
    tr_data=[signals(r) for r in tr_raw]
    va_data=[signals(r) for r in va_raw]
    labels=np.asarray(list(map(label,va)))
    profile=fit_reference([r[0] for r in tr_data],families,sha256_file(DEV))
    oof={mode:cross_fitted(tr_data,families,mode) for mode in set(MODES.values())}
    projected={mode:[transform(*r,profile,mode) for r in va_data] for mode in oof}
    legacy=active_model('IF-V3')
    legacy_score=calculate_anomaly_score(legacy,[extract_v3_features(r) for r in va_raw])
    validation={'V3':measures(labels,legacy_score>=legacy['threshold'],legacy_score)}
    trials=[]
    choices=[]
    for variant,mode in MODES.items():
        omitted=variant.removeprefix('without_') if variant.startswith('without_') else None
        desired=tuple(k for name,block in BLOCKS.items() if name!=omitted for k in block)
        fixed=train_model(oof[mode],desired,prune=False,missing_indicators=False)
        vectors,evidence=zip(*projected[mode])
        score=scores(fixed,vectors)
        if_only=threshold_search(labels,score,np.zeros(len(va),dtype=bool))
        rules={}
        combines={}
        for policy in ('strict','context'):
            flags=np.asarray([rule_flag(e,policy) for e in evidence])
            rules[policy]=measures(labels,flags,flags.astype(float))
            combines[policy]=threshold_search(labels,score,flags)
        result={'variant':variant,'features':fixed['preprocessor']['order'],
                'unavailable_in_train':fixed['preprocessor']['rejected'],'if_only':if_only,
                'rules':rules,'combined':combines,
                'constant_train_columns':[k for k in fixed['preprocessor']['order']
                                          if len({r.get(k) for r in oof[mode]})==1]}
        trials.append(result)
        for method,settings in [('if',if_only), *((p,v) for p,v in combines.items() if v)]:
            choices.append((objective(settings['metrics']),int(method=='if'),int(variant=='robust'),
                            variant,method,fixed,settings,result))
    winner=max((item for item in choices if item[3] in ('robust','iqr','without_missing')),key=lambda x:x[:3])
    _,_,_,variant,method,model,settings,trial=winner
    rule_best=max((p for p in trial['rules'] if trial['rules'][p]['fpr']<=.10),
                  key=lambda p:objective(trial['rules'][p]),default='strict')
    combo_options={p:v for p,v in trial['combined'].items() if v}
    combo_best=max(combo_options,key=lambda p:objective(combo_options[p]['metrics']),default=None)
    model.update(name='IF-V3.1',threshold=settings['threshold'],reference_v31=profile,
                 transformation=MODES[variant],variant=variant,
                 policies={'if_only':trial['if_only']['threshold'],'rules':rule_best,
                           'combined':combo_best,'combined_threshold':combo_options[combo_best]['threshold'] if combo_best else None,
                           'selected':method},experimental=True)
    save_model(MODEL,model)
    actual_sha=sha256_file(MODEL)
    write_json(MODEL.with_suffix('.json'),{'name':model['name'],'threshold':model['threshold'],'sha256':actual_sha})
    assert preserve()==archived
    write_json(OUT/'preservation.json',archived)
    write_json(OUT/'ablation.json',{'train_rows':len(tr),'train_families':len(set(families)),
                                  'validation_rows':len(va),'base_validation':validation,'trials':trials,
                                  'selected_variant':variant,'selected_method':method})
    write_json(OUT/'development_sha256.json',{'train':tr_sha,'validation':va_sha})
    explain_false_positives()
    write_json(MODELS/'features.json',{'columns':model['preprocessor']['order'],'schema':model['preprocessor']['schema'],
                                       'unavailable_in_train':trial['unavailable_in_train']})
    write_json(MODELS/'freeze.json',{'saved_at':now(),'model_sha256':actual_sha,'protocol_sha256':sha256_file(PROTOCOL),
        'development_sha256':sha256_file(DEV),'validation':settings,'policies':model['policies'],
        'features_sha256':sha256_file(MODELS/'features.json'),'variant':variant})
    print('Frozen V3.1',variant,method,settings)


def evaluate(rows,path):
    seal=load(MODELS/'freeze.json')
    assert seal['model_sha256']==sha256_file(MODEL)
    assert seal['protocol_sha256']==sha256_file(PROTOCOL)
    baseline=active_model('IF-V3')
    model=load_model(MODEL)
    raw,proof=read_images(rows)
    y=np.asarray(list(map(label,rows)))
    old=calculate_anomaly_score(baseline,[extract_v3_features(r) for r in raw])
    v,evidence=zip(*(transform(*signals(r),model['reference_v31'],model['transformation']) for r in raw))
    score=scores(model,v)
    choices=model['policies']
    rule=np.asarray([rule_flag(r,choices['rules']) for r in evidence])
    method={'V3':(old>=baseline['threshold'],old),
            'IF-V3.1':(score>=choices['if_only'],score),
            'rules':(rule,rule.astype(float))}
    if choices['combined']:
        plus=np.asarray([rule_flag(r,choices['combined']) for r in evidence])
        method['combined']=(plus|(score>=choices['combined_threshold']),score+plus.astype(float))
    summary={name:measures(y,p,rank) for name,(p,rank) in method.items()}
    decisions=[]
    for i,row in enumerate(rows):
        decisions.append({'image_id':row['image_id'],'family_id':row['family_id'],'scenario':row.get('scenario'),
                          'label':int(y[i]),'scores':{'V3':float(old[i]),'IF-V3.1':float(score[i])},
                          'decisions':{k:int(p[i]) for k,(p,_) in method.items()},
                          'features':{k:v[i].get(k) for k in model['preprocessor']['order']},'evidence':evidence[i]})
    write_json(path,{'evaluated_at':now(),'n':len(rows),'families':len({r['family_id'] for r in rows}),
                     'metrics':summary,'per_image':decisions,'sha256':proof,'model_sha256':seal['model_sha256']})
    print(path.name,summary)
    return summary


def regression():
    for f,name in [(CONTROLLED,'regression_100.json'),(V3FINAL,'regression_final_v3.json')]:
        evaluate(load(f)['rows'] if f==CONTROLLED else load(f), OUT/name)

if __name__=='__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('stage',choices=['train','regression'])
    {'train':train,'regression':regression}[cli.parse_args().stage]()


