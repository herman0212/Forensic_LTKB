from hashlib import sha256
from pathlib import Path

import pytest

from core.stage_b_quality import diversity, social_origin, survey_social, writer_bias
from scripts.collect_vision import BASE

FIXTURE = Path(__file__).parent / 'fixtures/minimal.jpg'


def records(tmp_path):
    folder = 'D01_Samsung_GalaxyS3Mini'
    nat_name = 'D01_I_nat_0010.jpg'
    social_name = 'D01_I_natFBH_0010.jpg'
    original = FIXTURE.read_bytes()
    processed = original[:2] + b'\xff\xfe\x00\x04AB' + original[2:]
    (tmp_path / nat_name).write_bytes(original)
    (tmp_path / social_name).write_bytes(processed)
    identity = Path(nat_name).stem
    parent = dict(image_id=identity, split='validation', device_id='D01', label='original',
                  source='VISION', source_url=f'{BASE}{folder}/images/nat/{nat_name}',
                  relative_path=nat_name, current_sha256=sha256(original).hexdigest())
    child = dict(image_id=Path(social_name).stem, parent_id=identity, split='validation', device_id='D01',
                 status='downloaded', variant='FBH', url=f'{BASE}{folder}/images/natFBH/{social_name}',
                 relative_path=social_name, sha256=sha256(processed).hexdigest())
    return parent, child


def test_social_requires_registered_pair_and_hashes(tmp_path):
    parent, child = records(tmp_path)
    proof = social_origin(parent, child, tmp_path)
    assert proof['verified'] and proof['native_sha256'] == parent['current_sha256']
    assert proof['social_sha256'] == child['sha256']
    for change in ({'url': child['url'].replace('0010', '0020')}, {'device_id': 'D02'},
                   {'sha256': '0' * 64}, {'split': 'test'}):
        with pytest.raises(ValueError):
            social_origin(parent, dict(child, **change), tmp_path)


def test_unmatched_social_retained_only_in_audit(tmp_path):
    parent, child = records(tmp_path)
    mismatched = dict(child, parent_id='unknown')
    usable, evidence = survey_social([parent], {'valid': child, 'unknown': mismatched}, tmp_path)
    assert set(usable) == {parent['image_id']}
    assert len(evidence['verified']) == 1
    assert evidence['excluded'][0]['status'] == 'unverified'


def test_diversity_and_writer_scan_does_not_use_test_partition():
    first = dict(image_id='source_copy', parent_id='source', scenario='M01', split='validation',
                 difficulty='hard', label='manipulated', modified_tags=['EXIF:DateTimeOriginal', 'EXIF:Software'],
                 history=[dict(requested=[['EXIF:DateTimeOriginal', '2018:01:02 10:10:10']])])
    second = dict(first, image_id='test_copy', split='test', difficulty='easy')
    evidence = diversity([first, second])
    assert {(item['split'], item['difficulty']) for item in evidence} == {('validation', 'hard'), ('test', 'easy')}
    entries = [dict(first, transformation_history=[dict(tool='ExifTool')]),
               dict(second, transformation_history=[dict(tool='OtherTool')])]
    metadata = {entry['image_id']: {'EXIF:IFD0:Software': 'ExifTool'} for entry in entries}
    result = writer_bias(entries, metadata, [first, second])
    assert result['tools']['manipulated'] == {'ExifTool': 1}
    assert result['common_changes_outside_requested_tags'] == {'EXIF:Software': 1}

