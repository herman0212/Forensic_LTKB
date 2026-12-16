"""Evidence-level triage for V3.1. The serialized forest is used unchanged."""
from core.exiftool import field
from forensic_support.v3_1 import finite, normalize

ALTITUDE_REFERENCES={0,1,2,3}
POLICIES=('severity','confidence','level','or','and','if','rules')


def tags(raw, name):
    return {key:value for key,value in raw.items() if key.startswith('EXIF:GPS:') and
            key.rsplit(':',1)[-1]==name}


def classify(raw, previous):
    evidence={category:[] for category in ('invalid','contradiction','missing','rare','processing')}
    altitude=tags(raw,'GPSAltitude')
    references=tags(raw,'GPSAltitudeRef')
    all_refs=[finite(v) for v in references.values()]
    if not altitude and references or altitude and not references:
        evidence['missing'].append('altitude_pair_incomplete')
    if any(ref not in ALTITUDE_REFERENCES for ref in all_refs):
        evidence['invalid'].append('altitude_ref_invalid' if altitude else 'orphan_altitude_ref_invalid')
    valid_refs={ref for ref in all_refs if ref in ALTITUDE_REFERENCES}
    if len(valid_refs)>1:
        evidence['contradiction'].append('multiple_altitude_references')
    if any(finite(v) is None or finite(v)<0 for v in altitude.values()):
        evidence['invalid'].append('altitude_magnitude_invalid')
    lat=field(raw,'GPSLatitude','GPS')
    lon=field(raw,'GPSLongitude','GPS')
    destinations=[(lat,field(raw,'GPSLatitudeRef','GPS'),90,{'n','s'},'n'),
                  (lon,field(raw,'GPSLongitudeRef','GPS'),180,{'e','w'},'e')]
    for value,ref,limit,accepted,positive in destinations:
        number=finite(value)
        if value is not None and (number is None or abs(number)>limit):
            evidence['invalid'].append('coordinate_domain')
        if value is not None and ref is None:
            evidence['missing'].append('hemisphere_reference')
        if value is not None and ref is not None and normalize(ref) not in accepted:
            evidence['invalid'].append('hemisphere_reference_invalid')
        if number is not None and number<0 and normalize(ref)==positive:
            evidence['contradiction'].append('coordinate_sign_conflict')
    if (lat is None)!=(lon is None):
        evidence['missing'].append('coordinate_pair_incomplete')
    if 'time_invalid' in previous['hard']:
        evidence['invalid'].append('time_invalid')
    if 'cross_container_device' in previous['hard']:
        evidence['contradiction'].append('cross_container_device')
    if 'time_inconsistent' in previous['contextual']:
        evidence['contradiction'].append('time_inconsistent')
    if 'gps_clock_gap' in previous['contextual']:
        evidence['rare'].append('gps_clock_gap')
    observed=previous['observed_makes_for_model']
    if 'device_pair_review' in previous['contextual']:
        evidence['rare'].append('device_pair_review')
    extreme=bool(altitude and len(valid_refs)==1 and all(ref in ALTITUDE_REFERENCES for ref in all_refs)
                 and any(finite(v) is not None and finite(v)>=10000 for v in altitude.values()))
    if extreme:
        evidence['rare'].append('gps_altitude_review')
    if any(raw[k] for k in raw if k.startswith('XMP:') and 'History' in k.rsplit(':',1)[-1]):
        evidence['processing'].append('declared_edit_history_unverified')
    # Strong structural checks are kept separate from high-confidence review hypotheses.
    structural=bool(set(evidence['invalid']) & {'altitude_ref_invalid','altitude_magnitude_invalid',
                                                 'coordinate_domain','hemisphere_reference_invalid'}
                    or 'coordinate_sign_conflict' in evidence['contradiction'])
    anchored_device=('device_pair_review' in evidence['rare'] and
                     len(observed)==1 and max(observed.values(),default=0)>=5)
    both_times=previous['timestamp_deltas_seconds']
    anchored_time=('time_inconsistent' in evidence['contradiction'] and
                   both_times[0] is not None and both_times[1] is not None and both_times[2]==0 and
                   min(both_times[:2])>=86400)
    anchored_altitude=extreme and lat is not None and lon is not None and not structural
    corroborated=anchored_device or anchored_time or anchored_altitude
    review=any(evidence[k] for k in ('invalid','contradiction','rare'))
    return {'categories':{k:sorted(set(v)) for k,v in evidence.items()},'structural':structural,
            'corroborated':corroborated,'review':review,
            'anchors':{'time':anchored_time,'device':anchored_device,'altitude':anchored_altitude},
            'altitude_observations':altitude,'altitude_reference_observations':references}


def decision(policy, score, threshold, proof):
    statistical=score>=threshold
    strong=proof['structural'] or proof['corroborated']
    if policy=='if':
        return statistical
    if policy=='rules':
        return strong
    if policy=='or':
        return statistical or proof['review']
    if policy=='and':
        return statistical and proof['review']
    if policy=='severity':
        return proof['structural'] or (proof['review'] and statistical)
    if policy=='confidence':
        return strong or (proof['review'] and statistical)
    if policy=='level':
        # Metadata alerts and statistical signals have separate levels and are never probabilities.
        return strong or statistical
    raise ValueError(policy)


def alert_level(proof, score, threshold):
    if proof['structural']:
        return 'structural'
    if proof['corroborated']:
        return 'corroborated_review'
    if score>=threshold:
        return 'statistical_review'
    if proof['review'] or proof['categories']['missing']:
        return 'information'
    return 'none'
