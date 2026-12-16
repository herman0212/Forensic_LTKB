from forensic_support.v3_1_fp import alert_level,classify,decision

EMPTY={'hard': [],'contextual': [],'observed_makes_for_model': {},
       'timestamp_deltas_seconds': [None,None,None]}


def test_integral_exif30_reference_with_altitude_is_recognized():
    e=classify({'EXIF:GPS:GPSAltitudeRef':2,'EXIF:GPS:GPSAltitude':77},EMPTY)
    assert not e['categories']['invalid']
    assert not e['structural']


def test_orphan_fractional_reference_reports_both_defects_without_alert():
    e=classify({'EXIF:GPS:GPSAltitudeRef':2.65},EMPTY)
    assert e['categories']['invalid']==['orphan_altitude_ref_invalid']
    assert e['categories']['missing']==['altitude_pair_incomplete']
    assert alert_level(e,.4,.54)=='information'
    assert not decision('level',.4,.54,e)


def test_duplicate_altitude_reference_stays_visible_without_high_alert():
    e=classify({'EXIF:GPS:GPSAltitudeRef':0,'EXIF:GPS:Copy1:GPSAltitudeRef':2,
                'EXIF:GPS:GPSAltitude':77},EMPTY)
    assert e['categories']['contradiction']==['multiple_altitude_references']
    assert not decision('level',.4,.54,e)


def test_extreme_altitude_remains_review_when_pair_and_coordinates_exist():
    e=classify({'EXIF:GPS:GPSAltitudeRef':0,'EXIF:GPS:GPSAltitude':25000,
                'EXIF:GPS:GPSLatitude':41,'EXIF:GPS:GPSLongitude':11,
                'EXIF:GPS:GPSLatitudeRef':'N','EXIF:GPS:GPSLongitudeRef':'E'},EMPTY)
    assert e['categories']['rare']==['gps_altitude_review']
    assert e['corroborated'] and not e['structural']
    assert decision('level',.4,.54,e)


def test_invalid_coordinate_escalation_and_plain_if_are_separate():
    e=classify({'EXIF:GPS:GPSLatitude':91},EMPTY)
    assert e['structural'] and e['categories']['missing']
    assert decision('level',.4,.54,e)
    assert not decision('if',.4,.54,e)
