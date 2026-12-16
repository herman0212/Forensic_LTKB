import hashlib
import io
import random
import shutil
from collections import Counter
from pathlib import Path
from threading import Event

import pytest

from core import dataset_variants
from core.dataset_partition import audit
from core.dataset_variants import DIFFICULTIES, SCENARIOS, build_variant, check_file, modifications, write_tags
from core.exiftool_reader import executable_path
from core.integrity import sha256_file
from scripts import collect_vision
from scripts.build_stage_b import ordered_parents

FIXTURE = Path(__file__).parent / 'fixtures/minimal.jpg'


def parent(identity, split, digest, relative='source.jpg'):
    return dict(image_id=identity, parent_id=None, relative_path=relative, source='VISION', source_url='example',
                device_id=identity, device_make='test camera', device_model=identity, label='original',
                scenario=None, difficulty=None, modified_tags=[], original_sha256=digest, current_sha256=digest,
                split=split, transformation_history=[])


class Response(io.BytesIO):
    def __init__(self, data, url):
        super().__init__(data)
        self.url = url
        self.status = 200
        self.headers = {'Content-Length': str(len(data))}

    def geturl(self):
        return self.url


def test_interrupted_download_retries_and_checkpoint_resumes(tmp_path, monkeypatch):
    monkeypatch.setattr(collect_vision, 'ROOT', tmp_path)
    monkeypatch.setattr(collect_vision.time, 'sleep', lambda _: None)
    url = 'https://example.invalid/pilot.jpg'
    row = dict(image_id='pilot', relative_path='files/pilot.jpg', url=url)
    body = FIXTURE.read_bytes()
    calls = []
    def request(target, timeout):
        calls.append(target)
        if len(calls) == 1:
            raise TimeoutError('test interruption')
        return Response(body, target)
    record = collect_vision.collect_one(row, {}, Event(), request)
    assert len(calls) == 2 and record['sha256'] == hashlib.sha256(body).hexdigest()
    assert collect_vision.collect_one(row, record, Event(), request) == record
    assert len(calls) == 2


def test_vision_plan_is_reproducible_and_keeps_pilot_in_train():
    folders = [f'D{i:02}_Brand_Model{i}' for i in range(1, 36)]
    catalogue = '\n'.join(f'/VISION/dataset/{folder}/images/nat/{folder[:3]}_I_nat_{index:04}.jpg'
                          for folder in folders for index in range(1, 101))
    pilot = [{'device_id': 'D01', 'image_id': 'D01_I_nat_0001'}]
    result = collect_vision.make_plan(catalogue, pilot)
    assert result == collect_vision.make_plan(catalogue, pilot)
    assert result['devices']['D01'] == 'train'
    assert all(row['image_id'] != pilot[0]['image_id'] for row in result['rows'])
    assert Counter(row['split'] for row in result['rows']) == {'train': 599, 'validation': 150, 'test': 150}


def test_audit_parent_split_hash_and_pilot_leak():
    src = parent('A', 'train', 'a' * 64)
    pilot_copy = parent('B', 'test', 'a' * 64, 'pilotcopy.jpg')
    variant = dict(parent('C', 'test', 'b' * 64, 'derived.jpg'), parent_id='A', label='manipulated',
                   scenario='M01', difficulty='hard', original_sha256='a' * 64,
                   modified_tags=['EXIF:DateTimeOriginal'], transformation_history=[{}])
    errors = audit([src, pilot_copy, variant], [src], {}, official=True)['errors']
    assert any('SHA-256 giữa' in msg for msg in errors)
    assert any('parent_id' in msg for msg in errors)
    assert any('Final Test' in msg for msg in errors)
    assert any('thiếu một hoặc nhiều nhãn' in msg for msg in errors)


def test_audit_all_labels_and_parent_group():
    entries = [parent('A', 'train', 'a' * 64)]
    for i, split in enumerate(('validation', 'test')):
        src = parent(f'P{i}', split, str(i + 1) * 64, f'{split}.jpg')
        entries.append(src)
        for j, label in enumerate(('manipulated', 'benign_processed')):
            entries.append(dict(parent(f'V{i}{j}', split, str(i * 2 + j + 3) * 64, f'{split}{label}.jpg'),
                                parent_id=src['image_id'], label=label, scenario='M01' if j == 0 else None,
                                difficulty='easy' if j == 0 else None, original_sha256=src['current_sha256'],
                                modified_tags=['EXIF:DateTimeOriginal'], transformation_history=[{}]))
    report = audit(entries, [], {}, official=True)
    assert not report['errors']


@pytest.mark.parametrize('scenario', SCENARIOS)
def test_controlled_variant_verified_and_source_unchanged(tmp_path, monkeypatch, scenario):
    monkeypatch.setattr(dataset_variants, 'ROOT', tmp_path)
    monkeypatch.setattr(dataset_variants, 'DERIVED', tmp_path / 'derived')
    source = tmp_path / 'source.jpg'
    shutil.copyfile(FIXTURE, source)
    tool = executable_path()
    write_tags(tool, source, ['-EXIF:DateTimeOriginal=2016:03:10 10:20:30', '-EXIF:Make=Camera',
                              '-EXIF:Model=Source Model', '-EXIF:Software=Lab test', '-EXIF:ISO=120'])
    digest = sha256_file(source)
    original, _ = check_file(source, tool, digest)
    entry = parent('still', 'validation', digest)
    for difficulty in DIFFICULTIES:
        result, delta = build_variant(entry, original, tool, scenario, difficulty)
        assert delta and result['transformation_history'][0]['verified']
        assert result['parent_id'] == 'still' and result['split'] == 'validation'
        assert result['original_sha256'] == digest == sha256_file(source)
        assert result['current_sha256'] == sha256_file(tmp_path / result['relative_path'])
        same, _ = build_variant(entry, original, tool, scenario, difficulty)
        assert same['current_sha256'] == result['current_sha256']


def test_missing_metadata_is_not_a_verified_deletion():
    with pytest.raises(ValueError):
        modifications('M05', 'easy', {}, random.Random(1))
    result = modifications('M01', 'hard', {}, random.Random(1))
    assert {name for name, _ in result} == {'EXIF:DateTimeOriginal', 'EXIF:CreateDate', 'EXIF:ModifyDate'}


def test_order_is_reproducible_and_spreads_devices():
    rows = [dict(image_id=f'{device}-{i}', device_id=device) for i in range(5) for device in ('A','B','C')]
    first = ordered_parents(rows, 'validation:M06')
    assert first == ordered_parents(list(reversed(rows)), 'validation:M06')
    assert len({row['device_id'] for row in first[:3]}) == 3

