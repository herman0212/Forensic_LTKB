import shutil
from pathlib import Path

import numpy as np
from PIL import Image

from core.dataset_variants import write_tags
from core.exiftool_reader import executable_path
from core.features import FEATURES
from core.integrity import sha256_file
from core.metadata_layout import is_layout_tag
from core.quality_near_duplicate import image_phash, near_pairs, reviewed_groups
from core.tool_artifacts import classify_deltas, control_report

FIXTURE = Path(__file__).parent / 'fixtures/minimal.jpg'


def test_feature_counts_ignore_layout_and_keep_time_offset():
    source = {'EXIF:IFD1:ThumbnailOffset': 120, 'EXIF:IFD1:ThumbnailLength': 50,
              'EXIF:ExifIFD:OffsetTimeOriginal': '+07:00',
              'EXIF:ExifIFD:DateTimeOriginal': '2020:01:01 08:00:00'}
    selected = {feature.name: feature.evaluate(source) for feature in FEATURES}
    assert selected['metadata_count'] == selected['exif_tag_count'] == 2
    assert selected['has_timezone'] == 1
    assert not is_layout_tag('EXIF:ExifIFD:OffsetTimeOriginal')


def test_artifact_audit_separates_requested_write_and_derived_values():
    before = {'EXIF:IFD1:ThumbnailOffset': 120, 'EXIF:ExifIFD:ISO': 100, 'File:System:FileName': 'a.jpg'}
    after = {'EXIF:IFD1:ThumbnailOffset': 140, 'EXIF:ExifIFD:ISO': 200, 'File:System:FileName': 'b.jpg',
             'EXIF:GPS:GPSVersionID': '2 3 0 0', 'Composite:GPSPosition': '5, 18'}
    result = classify_deltas(before, after, [('EXIF:ISO', '200')])
    assert {key: value['category'] for key, value in result.items()} == {
        'EXIF:IFD1:ThumbnailOffset': 'internal_layout', 'EXIF:ExifIFD:ISO': 'intended',
        'File:System:FileName': 'observation_context', 'EXIF:GPS:GPSVersionID': 'unrequested_embedded',
        'Composite:GPSPosition': 'composite',
    }
    gps_change = classify_deltas({}, {'EXIF:GPS:Copy1:GPSLatitude': 17.1234},
                                 [('GPS:GPSLatitude', '17.1234')])
    assert gps_change['EXIF:GPS:Copy1:GPSLatitude']['category'] == 'intended_raw_representation'
    removed = classify_deltas(before, {}, [('EXIF:all', '')])
    assert removed['EXIF:ExifIFD:ISO']['category'] == 'intended'


def test_rewrite_control_preserves_source_and_substantive_exif(tmp_path):
    source = tmp_path / 'source.jpg'
    shutil.copyfile(FIXTURE, source)
    tool = executable_path()
    write_tags(tool, source, ['-EXIF:Software=Example camera', '-EXIF:DateTimeOriginal=2020:01:01 08:00:00'])
    digest = sha256_file(source)
    control = control_report(dict(image_id='p', split='validation', relative_path=source.name, current_sha256=digest),
                             tool, tmp_path)
    assert control['source_sha256'] == control['source_sha256_after'] == digest == sha256_file(source)
    assert control['status'] in {'verified_rewrite', 'no_byte_change'}
    if control['status'] == 'verified_rewrite':
        assert control['sha256'] != digest
        assert sha256_file(tmp_path / control['relative_path']) == control['sha256']
        reused = control_report(dict(image_id='p', split='validation', relative_path=source.name,
                                     current_sha256=digest), tool, tmp_path, control)
        assert reused['sha256'] == control['sha256']


def test_phash_handles_resize_and_groups_reviewed_cross_split_pairs(tmp_path):
    pixels = np.zeros((96, 96), dtype=np.uint8)
    pixels[8:68, 7:32] = 220
    pixels[52:85, 45:86] = 160
    original = Image.fromarray(pixels)
    first = tmp_path / 'first.jpg'
    second = tmp_path / 'second.jpg'
    original.save(first)
    original.resize((60, 60), Image.Resampling.LANCZOS).save(second)
    a, b = image_phash(first, 1), image_phash(second, 1)
    assert (a ^ b).bit_count() <= 6
    rows = [dict(image_id='aa', parent_id=None, split='train', current_sha256='1'*64, relative_path=first.name),
            dict(image_id='bb', parent_id=None, split='test', current_sha256='2'*64, relative_path=second.name),
            dict(image_id='b-child', parent_id='bb', split='test', current_sha256='3'*64, relative_path=second.name)]
    pairs = near_pairs(rows, {'aa':a, 'bb':b, 'b-child':b})
    assert len(pairs) == 1 and pairs[0]['observed_pairs'] == 2
    review = dict(image_ids=['aa', 'bb'], sha256=['1'*64, '2'*64], decision='same_scene')
    groups, stale = reviewed_groups(rows, [review, dict(review, sha256=['f'*64, '2'*64])])
    assert len(stale) == 1
    assert groups == [dict(group_id='aa', parent_ids=['aa', 'bb'], image_ids=['aa', 'bb', 'b-child'],
                           splits=['test', 'train'])]


def test_quality_feature_scan_uses_verified_control_without_test_data(tmp_path, monkeypatch):
    from scripts import dataset_quality_control as qc

    monkeypatch.setattr(qc, 'ROOT', tmp_path)
    monkeypatch.setattr(qc, 'check_file', lambda path, executable, digest: (
        {'File:FileSize': 102, 'EXIF:IFD1:ThumbnailOffset': 140, 'EXIF:ExifIFD:ISO': 100}, {}))
    rows = [dict(image_id='t', device_id='A', label='original', split='train'),
            dict(image_id='v', device_id='B', label='original', split='validation'),
            dict(image_id='f', device_id='C', label='original', split='test')]
    shared = {'File:FileSize': 100, 'EXIF:IFD1:ThumbnailOffset': 120, 'EXIF:ExifIFD:ISO': 100}
    records = dict(t=shared, v=shared, f={'EXIF:ExifIFD:ISO': 6400})
    controls = [dict(split='validation', status='verified_rewrite', parent_id='v',
                     relative_path='copy.jpg', sha256='0'*64)]
    report = qc.feature_risks(rows, records, controls, 'exiftool')
    assert report['train_images'] == 1 and report['features']['iso']['summary']['max'] == 100
    assert report['features']['file_size']['rewrite_changed'] == 1
    assert report['features']['exif_tag_count']['rewrite_changed'] == 0
