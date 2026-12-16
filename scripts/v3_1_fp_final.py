"""Assemble a blind VISION holdout, then replay V3 and V3.1 on its sealed rows."""
import hashlib
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

from v3_1_experiment import (ROOT,OUT,MODELS,MODEL,PROTOCOL,label,now,read_images,load,write_json,sha256_file,
                              executable_path,check_file,write_tags,build_variant,action,metadata_verified,
                              round_robin)
from run_experiment import image_payload
from core.dataset_variants import DIFFICULTIES
from v3_1_fp_study import OUT,SEAL,evaluate,snapshot

SEQUENCE=('TIME','GPS','DEVICE','M01','M02','M03','M04','M05','M06')
PROTOCOL=OUT/'protocol.json'
DIRECT=OUT/'independent_variants'


def create_copy(parent,scenario,raw,exe):
    src=ROOT/parent['relative_path']
    ident=f"{parent['image_id']}__V31FP_{scenario}"
    if scenario=='CAPTION':
        args=[('IFD0:ImageDescription','VISION study reference caption')]
    elif scenario=='REWRITE':
        args=[('IFD0:Software','VISION study metadata editor')]
    else:
        args=action(scenario,raw)
        if not args:
            raise ValueError('Metadata prerequisite unavailable')
    DIRECT.mkdir(exist_ok=True)
    result=DIRECT/f'{ident}.jpg'
    with TemporaryDirectory(dir=DIRECT) as temp:
        current=Path(temp)/result.name
        shutil.copyfile(src,current)
        assert sha256_file(current)==parent['current_sha256']
        notes=write_tags(exe,current,[f'-{key}={value}' for key,value in args])
        after,_=check_file(current,exe)
        if scenario in ('CAPTION','REWRITE'):
            assert after.get('EXIF:'+args[0][0])==args[0][1]
            protected=('DateTimeOriginal','CreateDate','ModifyDate','GPSLatitude','GPSLongitude','GPSAltitude','Make','Model','LensModel')
            for tag in protected:
                old={k:v for k,v in raw.items() if k.rsplit(':',1)[-1]==tag}
                new={k:v for k,v in after.items() if k.rsplit(':',1)[-1]==tag}
                assert old==new,(ident,tag)
        elif not metadata_verified(scenario,raw,after,args):
            raise ValueError('Requested tags were not verified')
        assert image_payload(current)==image_payload(src)
        digest=sha256_file(current)
        assert digest!=parent['current_sha256'] and sha256_file(src)==parent['current_sha256']
        if result.exists():
            assert sha256_file(result)==digest
        else:
            current.replace(result)
    return {**parent,'image_id':ident,'parent_id':parent['image_id'],'relative_path':result.relative_to(ROOT).as_posix(),
            'current_sha256':digest,'label':'benign_processed' if scenario in ('CAPTION','REWRITE') else 'manipulated',
            'scenario':scenario,'requested':args,'exiftool_warnings':notes}


def benign_variant(parent,raw,exe,index):
    operations=('CAPTION','privacy_gps','editor_export','REWRITE')
    for shift in range(len(operations)):
        kind=operations[(index+shift)%len(operations)]
        try:
            if kind in ('CAPTION','REWRITE'):
                return create_copy(parent,kind,raw,exe)
            variant,_=build_variant(parent,raw,exe,kind,derived_root=DIRECT/'benign')
            return {**variant,'scenario':kind,'family_id':parent['family_id']}
        except ValueError:
            continue
    raise ValueError('No prespecified benign operation fits the JPEG')


def assemble():
    audit=load(OUT/'eligibility_audit.json')
    collected=load(OUT/'collection.json')
    assert collected['status']=='complete' and audit['eligible_families']>=20
    assert audit['eligible_devices']>=4 and audit['protocol_sha256']==sha256_file(PROTOCOL)
    pool=list(round_robin(r for rows in audit['eligible'].values() for r in rows))
    exe=executable_path()
    cache={}
    family_used=set()
    rows=[]
    for index in range(20):
        scenario=SEQUENCE[index%len(SEQUENCE)]
        for attempt in range(len(SEQUENCE)):
            planned=SEQUENCE[(index+attempt)%len(SEQUENCE)]
            for candidate in pool:
                family=candidate['family_id']
                if family in family_used:
                    continue
                parent={**candidate,'current_sha256':candidate['sha256'],'original_sha256':candidate['sha256'],
                        'split':'test','label':'original','scenario':None}
                try:
                    if candidate['image_id'] not in cache:
                        cache[candidate['image_id']]=check_file(ROOT/parent['relative_path'],exe,parent['sha256'])[0]
                    raw=cache[candidate['image_id']]
                    if planned in SEQUENCE[:3]:
                        positive=create_copy(parent,planned,raw,exe)
                    else:
                        positive,_=build_variant(parent,raw,exe,planned,DIFFICULTIES[index%3],derived_root=DIRECT/'archived_protocol')
                        positive['family_id']=family
                        assert image_payload(ROOT/positive['relative_path'])==image_payload(ROOT/parent['relative_path'])
                    benign=benign_variant(parent,raw,exe,index)
                except (ValueError,OSError,AssertionError):
                    continue
                rows.extend((parent,positive,benign))
                family_used.add(family)
                break
            else:
                continue
            break
        else:
            raise ValueError(f'Cannot verify derived controls for family {index} requested {scenario}')
    assert len(rows)==60 and sum(map(label,rows))==20 and len(family_used)==20
    assert {r['scenario'] for r in rows if label(r)}.issuperset(SEQUENCE[:3])
    assert len({r['current_sha256'] for r in rows})==60
    _,proof=read_images(rows)
    write_json(OUT/'independent_sha256_before_scoring.json',proof)
    write_json(OUT/'independent_manifest.json',rows)
    receipt={'frozen_at':now(),'manifest_sha256':sha256_file(OUT/'independent_manifest.json'),
             'eligibility_sha256':sha256_file(OUT/'eligibility_audit.json'),
             'model_and_threshold_sha256':sha256_file(SEAL),
             'protocol_sha256':sha256_file(PROTOCOL),'no_measurements_used_for_selection':True}
    write_json(OUT/'independent_freeze.json',receipt)


def run():
    if not (OUT/'independent_freeze.json').exists():
        assemble()
    freeze=load(OUT/'independent_freeze.json')
    assert freeze['manifest_sha256']==sha256_file(OUT/'independent_manifest.json')
    assert freeze['model_and_threshold_sha256']==sha256_file(SEAL)
    evaluate(load(OUT/'independent_manifest.json'),OUT/'independent_results.json')
    assert snapshot()==load(OUT/'preserved_v31.json')
    assert freeze['manifest_sha256']==sha256_file(OUT/'independent_manifest.json')


if __name__=='__main__':
    run()




