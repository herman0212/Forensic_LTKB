"""Seal and evaluate alternative false-positive policies on the frozen V3.1 forest."""
import argparse
from collections import Counter
from pathlib import Path

import numpy as np
from v3_1_experiment import (ROOT,MODEL,DEV,CONTROLLED,load,write_json,read_images,sha256_file,
                              now,label,measures,protected_hashes)
from core.isolation_forest import load_model
from forensic_support.v3_1 import signals,transform,scores,rule_flag
from forensic_support.v3_1_fp import POLICIES,classify,decision,alert_level

OUT=ROOT/'outputs/v3_1_fp'
RULE_SOURCE=ROOT/'forensic_support/v3_1_fp.py'
SEAL=OUT/'policy_freeze.json'


def snapshot():
    stable=protected_hashes()
    paths=[p for base in ('outputs/v3_1','models/v3_1') for p in (ROOT/base).rglob('*') if p.is_file()]
    paths.extend([ROOT/'forensic_support/v3_1.py',ROOT/'scripts/v3_1_experiment.py',
                  ROOT/'scripts/analyze_v3_1.py', ROOT/'run_v3_1.bat',CONTROLLED])
    stable.update({p.relative_to(ROOT).as_posix():sha256_file(p) for p in paths})
    return stable


def values(rows):
    model=load_model(MODEL)
    raw,proof=read_images(rows)
    transformed=[transform(*signals(r),model['reference_v31'],model['transformation']) for r in raw]
    vector,previous=zip(*transformed)
    evidence=[classify(record,old) for record,old in zip(raw,previous)]
    statistical=scores(model,vector)
    old_rules=np.asarray([rule_flag(r,model['policies']['combined']) for r in previous])
    old=(statistical>=model['policies']['combined_threshold'])|old_rules
    return model,statistical,evidence,old,old_rules,proof


def rank(policy,statistical,evidence):
    # Forced decisions occupy disjoint ordinal buckets. Within a bucket use the forest score.
    ranked=[]
    for score,row in zip(statistical,evidence):
        low=decision(policy,-1,0,row)
        high=decision(policy,1,0,row)
        ranked.append(float(score) if low!=high else (1.0 if low else -1.0))
    return np.asarray(ranked)


def test_methods(rows,threshold,model,statistical,evidence,old,old_rules):
    y=np.asarray(list(map(label,rows)))
    result={'published':measures(y,old,statistical+old_rules.astype(float))}
    predictions={'published':old}
    for policy,cut in threshold.items():
        p=np.asarray([decision(policy,s,cut,e) for s,e in zip(statistical,evidence)])
        result[policy]=measures(y,p,rank(policy,statistical,evidence))
        predictions[policy]=p
    return result,predictions


def select():
    assert not SEAL.exists()
    archived=snapshot()
    rows=[r for r in load(DEV) if r['split']=='validation']
    model,statistical,evidence,old,old_rules,proof=values(rows)
    baseline=model['policies']['combined_threshold']
    y=np.asarray(list(map(label,rows)))
    thresholds=np.r_[0,np.unique(statistical),np.nextafter(max(statistical),np.inf)]
    ablation={}
    candidates=[]
    for i,policy in enumerate(POLICIES):
        ranked=rank(policy,statistical,evidence)
        fixed=np.asarray([decision(policy,s,baseline,e) for s,e in zip(statistical,evidence)])
        feasible=[]
        for cut in thresholds:
            pred=np.asarray([decision(policy,s,cut,e) for s,e in zip(statistical,evidence)])
            fp=int(np.sum(pred & (y==0)))
            if 10*fp<=np.sum(y==0):
                tp=int(np.sum(pred & (y==1)))
                feasible.append((tp,-fp,float(cut),pred))
        best=max(feasible,key=lambda item:item[:3]) if feasible else None
        selected=({'threshold':best[2],'metrics':measures(y,best[3],ranked)} if best else None)
        ablation[policy]={'published_threshold_metrics':measures(y,fixed,ranked),'constrained_validation':selected}
        if selected:
            m=selected['metrics']
            candidates.append(((m['recall'],-m['fpr'],m['roc_auc'],-i),policy,selected))
    _,policy,best=max(candidates,key=lambda item:item[0])
    wrapper={'version':'V3.1-FP','frozen_at':now(),'policy':policy,'threshold':best['threshold'],
             'thresholds':{k:x['constrained_validation']['threshold'] for k,x in ablation.items() if x['constrained_validation']},
             'validation_metrics':best['metrics'],'schema_sha256':sha256_file(RULE_SOURCE),
             'model_sha256':sha256_file(MODEL),'protocol_sha256':sha256_file(OUT/'protocol.json'),
             'validation_source_sha256':sha256_file(DEV)}
    write_json(OUT/'preserved_v31.json',archived)
    write_json(OUT/'validation_ablation.json',{'published':measures(y,old,statistical+old_rules.astype(float)),
                                              'methods':ablation,'n':len(rows),'sha256':proof})
    write_json(SEAL,wrapper)
    print(wrapper)


def evaluate(rows,destination):
    seal=load(SEAL)
    assert sha256_file(RULE_SOURCE)==seal['schema_sha256']
    assert sha256_file(MODEL)==seal['model_sha256']
    assert sha256_file(OUT/'protocol.json')==seal['protocol_sha256']
    assert snapshot()==load(OUT/'preserved_v31.json')
    model,statistical,evidence,old,old_rules,proof=values(rows)
    metrics,predictions=test_methods(rows,seal['thresholds'],model,statistical,evidence,old,old_rules)
    output=[]
    for i,row in enumerate(rows):
        output.append({'image_id':row['image_id'],'family_id':row['family_id'],'label':label(row),
                       'scenario':row.get('scenario'),'device_id':row['device_id'],
                       'score':float(statistical[i]),'level':alert_level(evidence[i],statistical[i],seal['threshold']),
                       'policy_decisions':{k:int(p[i]) for k,p in predictions.items()},'evidence':evidence[i]})
    write_json(destination,{'metrics':metrics,'selected':seal['policy'],'selected_metrics':metrics[seal['policy']],
                            'sha256':proof,'policy_seal_sha256':sha256_file(SEAL),'per_image':output,'evaluated_at':now()})
    assert snapshot()==load(OUT/'preserved_v31.json')
    print(destination.name,metrics['published'],metrics[seal['policy']])


def regression():
    evaluate(load(CONTROLLED)['rows'],OUT/'regression_97_3.json')


if __name__=='__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('stage',choices=('select','regression'))
    {'select':select,'regression':regression}[cli.parse_args().stage]()
