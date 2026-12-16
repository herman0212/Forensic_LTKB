"""V3.1 interpretable evidence and Isolation Forest input, alongside the sealed V3."""
from collections import Counter, defaultdict
from datetime import datetime, timezone
from math import isfinite, log1p

from core.exiftool import check_metadata_consistency, field
from core.isolation_forest import (build_reference_profile, extract_v3_features,
                                   preprocess_features)

BASE = ('gps_altitude_valid', 'has_coordinates', 'exposure_iso_normalized',
        'exposure_value', 'orientation_valid')
TIME = ('time_capture_create', 'time_capture_modify', 'time_create_modify',
        'time_invalid_count', 'time_container_conflicts', 'time_gps_utc')
GPS = ('gps_coordinates_invalid', 'gps_incomplete', 'gps_altitude_invalid',
       'gps_signed_altitude_log')
DEVICE = ('device_observed_conflict', 'device_model_make_conflict', 'device_profile_backoff')
PROFILE_FIELDS = ('aspect_ratio', 'iso', 'exposure_time', 'f_number', 'focal_length',
                  'gps_altitude', 'exposure_iso_normalized')
PROFILE = tuple('v31_profile_'+name for name in PROFILE_FIELDS)
MISSING = tuple('absent_'+name for name in (*BASE, *TIME, *GPS, *DEVICE, *PROFILE))
TIMES = ('DateTimeOriginal', 'CreateDate', 'ModifyDate')
OFFSETS = ('OffsetTimeOriginal', 'OffsetTimeDigitized', 'OffsetTime')
XMP_TIMES = ('DateTimeOriginal', 'CreateDate', 'ModifyDate')


def normalize(value):
    return ' '.join(str(value or '').casefold().split())


def finite(value):
    try:
        parsed=float(value)
    except (TypeError, ValueError):
        return None
    return parsed if isfinite(parsed) else None


def moment(value, offset=None):
    if value is None:
        return None
    text=str(value).strip()
    if len(text)>=10:
        text=text[:10].replace(':','-')+text[10:]
    if offset and len(text)==19:
        text+=str(offset)
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None


def separation(a,b):
    if a is None or b is None or (a.utcoffset() is None)!=(b.utcoffset() is None):
        return None
    return abs((a-b).total_seconds())


def signals(raw):
    legacy=check_metadata_consistency(raw)
    values=extract_v3_features(raw,legacy)
    tags=[field(raw,t,'EXIF') for t in TIMES]
    time=[moment(value,field(raw,zone,'EXIF')) for value,zone in zip(tags,OFFSETS)]
    day=field(raw,'GPSDateStamp','GPS')
    clock=field(raw,'GPSTimeStamp','GPS')
    utc=moment(f'{day} {clock}+00:00') if day is not None and clock is not None else None
    gps_delta=separation(time[0],utc) if time[0] and time[0].utcoffset() is not None else None
    distances=[separation(time[i],time[j]) for i,j in ((0,1),(0,2),(1,2))]
    xmp=[moment(field(raw,t,'XMP')) for t in XMP_TIMES]
    across=[separation(a,b) for a,b in zip(time,xmp)]
    comparable=[d for d in across if d is not None]
    invalid_times=sum(value is not None and parsed is None for value,parsed in zip(tags,time))
    for i,k in enumerate(TIME[:3]):
        values[k]=None if distances[i] is None else log1p(distances[i])
    values.update(time_invalid_count=invalid_times,
                  time_container_conflicts=sum(d>60 for d in comparable) if comparable else None,
                  time_gps_utc=None if gps_delta is None else log1p(gps_delta))
    lat,lon,latref,lonref=[field(raw,k,'GPS') for k in ('GPSLatitude','GPSLongitude','GPSLatitudeRef','GPSLongitudeRef')]
    alt,ref=[field(raw,k,'GPS') for k in ('GPSAltitude','GPSAltitudeRef')]
    a,b,z=map(finite,(lat,lon,alt))
    coord_bad=any(v is not None and (n is None or abs(n)>lim) for v,n,lim in ((lat,a,90),(lon,b,180)))
    coord_bad|=any(v is not None and normalize(v) not in allowed
                   for v,allowed in ((latref,{'n','s'}),(lonref,{'e','w'})))
    # Raw EXIF DMS is commonly unsigned. An explicit negative magnitude conflicting with N/E is invalid.
    coord_bad|=bool(a is not None and a<0 and normalize(latref)=='n'
                    or b is not None and b<0 and normalize(lonref)=='e')
    partial=(lat is None)!=(lon is None) or (lat is not None and lon is not None and (latref is None or lonref is None))
    alt_bad=(alt is not None and (z is None or z<0)) or (ref is not None and finite(ref) not in (0,1))
    signed=z*(1 if finite(ref)==0 else -1) if z is not None and not alt_bad and ref is not None else None
    values.update(gps_coordinates_invalid=int(coord_bad),gps_incomplete=int(partial),
                  gps_altitude_invalid=int(alt_bad),gps_signed_altitude_log=None if signed is None else
                  (1 if signed>=0 else -1)*log1p(abs(signed)))
    identity={key:normalize(field(raw,key,'EXIF')) for key in ('Make','Model','LensMake','LensModel')}
    alternate={key:normalize(field(raw,key,'XMP')) for key in identity}
    pairs=[key for key in identity if identity[key] and alternate[key]]
    contradictions=[key for key in pairs if identity[key]!=alternate[key]]
    values.update(_make=identity['Make'],_model=identity['Model'],_lens=identity['LensModel'],
                  device_observed_conflict=int(bool(contradictions)) if pairs else None)
    days=bool(distances[0] is not None and distances[1] is not None and distances[2]==0
              and min(distances[:2])>=86400)
    hard=[]
    contextual=[]
    if invalid_times:
        hard.append('time_invalid')
    if coord_bad or alt_bad:
        hard.append('gps_invalid')
    if contradictions:
        hard.append('cross_container_device')
    if days or any(d>86400 for d in comparable):
        contextual.append('time_inconsistent')
    if gps_delta is not None and gps_delta>=86400:
        contextual.append('gps_clock_gap')
    if partial:
        contextual.append('gps_incomplete')
    if signed is not None and abs(signed)>=10000:
        contextual.append('gps_altitude_review')
    return values, {'hard':hard,'contextual':contextual,'timestamp_deltas_seconds':distances,
                   'utc_gps_delta_seconds':gps_delta,'cross_container_time_seconds':across,
                   'signed_altitude_m':signed,'exif_identity':identity,'xmp_identity':alternate,
                   'identity_cross_container_differences':contradictions,
                   'altitude_reference_missing':bool(alt is not None and ref is None)}


def fit_reference(values, families, receipt=None):
    base=build_reference_profile(values,families,min_support=5,train_sha256=receipt)
    known=defaultdict(lambda:defaultdict(set))
    lenses=defaultdict(set)
    for row,family in zip(values,families):
        if row['_make'] and row['_model']:
            known[row['_model']][row['_make']].add(family)
            if row['_lens']:
                lenses[row['_make']+'|'+row['_model']+'|'+row['_lens']].add(family)
    base['observed_makes_by_model']={model:{make:len(ids) for make,ids in makes.items()}
                                   for model,makes in known.items()}
    base['lens_support']={key:len(ids) for key,ids in lenses.items()}
    return base


def transform(features, evidence, profile, mode):
    make,model,lens=(features[k] for k in ('_make','_model','_lens'))
    declared=profile['observed_makes_by_model'].get(model,{})
    supported={key for key,count in declared.items() if count>=2}
    conflict=bool(make and model and len(supported)==1 and make not in declared)
    pair=profile['models'].get(make,{}).get(model)
    if conflict or any(k in ('Make','Model') for k in evidence['identity_cross_container_differences']):
        pair=None
    global_=profile['global_profile']
    context=[*evidence['contextual'],*(['device_pair_review'] if conflict else [])]
    result={**features,'device_model_make_conflict':int(conflict) if supported and make else None,
            'device_profile_backoff':int(pair is None)}
    levels={}
    global_deviations={}
    for key in PROFILE_FIELDS:
        global_stats=global_['numeric'][key]
        pair_stats=pair['numeric'][key] if pair else {}
        use_pair=pair_stats.get('n',0)>=5
        value=finite(features.get(key))
        def deviation(stats):
            if value is None or not stats.get('n'):
                return None
            difference=abs(value-stats['median'])
            scale=stats['iqr'] if mode=='iqr' else max(stats['iqr'],1.4826*stats['mad'])
            # This preserves an ordered signal for a constant reference group.
            if not scale:
                scale=max(abs(stats['median'])*.05,1e-6)
            return log1p(difference/scale)
        result['v31_profile_'+key]=deviation(pair_stats if use_pair else global_stats)
        global_deviations[key]=deviation(global_stats)
        levels[key]='model' if use_pair else 'global'
    result.update({'absent_'+key:int(result.get(key) is None)
                   for key in (*BASE,*TIME,*GPS,*DEVICE,*PROFILE)})
    return result,{**evidence,'contextual':context,
                   'profile_level':'model' if pair else 'global','per_field_profile':levels,
                   'profile_families':(pair or global_)['support'],'observed_makes_for_model':declared,
                   'observed_lens_families':profile['lens_support'].get(make+'|'+model+'|'+lens,0),
                   'global_deviations':global_deviations}


def rule_flag(evidence, policy):
    return bool(evidence['hard'] or (policy=='context' and evidence['contextual']))


def scores(bundle, rows):
    matrix=preprocess_features(rows,bundle['preprocessor'])
    return -bundle['estimator'].score_samples(matrix)
