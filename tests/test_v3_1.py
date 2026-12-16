from forensic_support.v3_1 import fit_reference, rule_flag, signals, transform


def test_time_relations_keep_missing_timezone_explicit():
    features, evidence = signals({
        'EXIF:ExifIFD:DateTimeOriginal': '2017:03:01 12:00:00',
        'EXIF:ExifIFD:CreateDate': '2017:02:01 12:00:00',
        'EXIF:IFD0:ModifyDate': '2017:02:01 12:00:00',
        'EXIF:GPS:GPSDateStamp': '2017:03:01',
        'EXIF:GPS:GPSTimeStamp': '12:00:00',
    })
    assert features['time_capture_create'] > 0
    assert features['time_create_modify'] == 0
    assert features['time_gps_utc'] is None
    assert not rule_flag(evidence, 'strict') and rule_flag(evidence, 'context')


def test_gps_extreme_is_contextual_not_structurally_invalid():
    features, evidence = signals({'EXIF:GPS:Copy1:GPSAltitude': 25000, 'EXIF:GPS:GPSAltitudeRef': 0})
    assert features['gps_altitude_invalid'] == 0
    assert evidence['signed_altitude_m'] == 25000
    assert 'gps_altitude_review' in evidence['contextual']
    assert 'gps_invalid' not in evidence['hard']


def test_gps_requires_coordinate_domains_and_hemisphere_references():
    features, evidence = signals({'EXIF:GPS:GPSLatitude': 95, 'EXIF:GPS:GPSLongitude': 32,
                                  'EXIF:GPS:GPSLatitudeRef':'N'})
    assert features['gps_coordinates_invalid'] == 1
    assert features['gps_incomplete'] == 1
    assert 'gps_invalid' in evidence['hard']


def test_device_warning_survives_fallback_with_train_evidence():
    base, _ = signals({'EXIF:IFD0:Make':'HUAWEI','EXIF:IFD0:Model':'EVA-L09'})
    profile = fit_reference([base] * 5,[str(i) for i in range(5)])
    changed, info = signals({'EXIF:IFD0:Make':'Canon','EXIF:IFD0:Model':'EVA-L09'})
    transformed, evidence = transform(changed,info,profile,'mad')
    assert evidence['profile_level'] == 'global'
    assert evidence['observed_makes_for_model'] == {'huawei':5}
    assert 'device_pair_review' in evidence['contextual']
    assert transformed['absent_time_capture_create'] == 1


def test_unobserved_device_is_not_declared_incompatible():
    base, _ = signals({'EXIF:IFD0:Make':'HUAWEI','EXIF:IFD0:Model':'EVA-L09'})
    profile = fit_reference([base] * 5,[str(i) for i in range(5)])
    changed, info = signals({'EXIF:IFD0:Make':'Canon','EXIF:IFD0:Model':'Unknown New Model'})
    transformed, evidence = transform(changed,info,profile,'mad')
    assert evidence['profile_level'] == 'global'
    assert transformed['device_model_make_conflict'] is None
    assert 'device_pair_review' not in evidence['contextual']
