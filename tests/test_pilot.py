import hashlib
import shutil
import subprocess
from pathlib import Path

import pytest

from forensic_support import exiftool_reader
from forensic_support.exiftool_reader import ExifToolError, executable_path, read_batch
from forensic_support.format_validator import validate_jpeg
from core.sha256 import sha256_file
from forensic_support.metadata_survey import field, gps_capture_diff, gps_valid, missing_ratio

FIXTURE = Path(__file__).parent / 'fixtures/minimal.jpg'


@pytest.fixture
def jpeg(tmp_path):
    return Path(shutil.copyfile(FIXTURE, tmp_path / 'ảnh thử nghiệm.jpg'))


@pytest.fixture
def exiftool():
    try:
        return executable_path()
    except ExifToolError as error:
        pytest.fail(str(error))


def test_jpeg_with_correct_signature(jpeg):
    validate_jpeg(jpeg)


def test_jpeg_with_other_extension(jpeg):
    validate_jpeg(jpeg.rename(jpeg.with_suffix('.bin')))


@pytest.mark.parametrize('content', [b'not a JPEG', b'\x89PNG\r\n\x1a\n', b'\xff\xd8\xff\xd9'])
def test_reject_invalid_jpeg_with_jpg_extension(jpeg, content):
    jpeg.write_bytes(content)
    with pytest.raises(ValueError):
        validate_jpeg(jpeg)


def test_reject_truncated_jpeg(jpeg):
    jpeg.write_bytes(jpeg.read_bytes()[:-2])
    with pytest.raises(ValueError):
        validate_jpeg(jpeg)


def test_exact_sha256_and_detect_change(jpeg):
    before = sha256_file(jpeg)
    assert before == hashlib.sha256(jpeg.read_bytes()).hexdigest()
    with jpeg.open('ab') as stream:
        stream.write(b'changed')
    assert sha256_file(jpeg) != before


def test_exiftool_unicode_batch_no_exif_no_gps(jpeg, exiftool):
    another = Path(shutil.copyfile(jpeg, jpeg.parent / 'bản thứ hai.jpg'))
    originals = {path: sha256_file(path) for path in (jpeg, another)}
    results = read_batch(list(originals), exiftool, 45)
    assert set(results) == set(originals)
    for path, metadata in results.items():
        assert sha256_file(path) == originals[path]
        assert field(metadata, 'ImageWidth') == 8
        assert field(metadata, 'Make') is None
        assert field(metadata, 'GPSLatitude') is None
        assert not any(key.startswith('EXIF:') for key in metadata)


def test_same_tag_distinct_groups(jpeg, exiftool):
    result = subprocess.run([exiftool, '-charset', 'filename=UTF8', '-@', '-'],
                            input=('-overwrite_original\n-EXIF:Make=Fixture EXIF\n-XMP-tiff:Make=Fixture XMP\n'
                                   + jpeg.as_posix() + '\n').encode('utf-8'),
                            capture_output=True, check=True, timeout=30)
    assert b'1 image files updated' in result.stdout
    record = read_batch([jpeg], exiftool)[jpeg]
    assert {value for key, value in record.items() if key.endswith(':Make')} == {'Fixture EXIF', 'Fixture XMP'}


def test_duplicate_json_keys_rejected():
    with pytest.raises(ValueError, match='trùng'):
        exiftool_reader.distinct_keys([('EXIF:IFD0:Make', 'a'), ('EXIF:IFD0:Make', 'b')])


def test_same_tag_same_group_copies(jpeg, exiftool):
    image = jpeg.read_bytes()
    segments = b''.join(b'\xff\xfe' + (len(msg) + 2).to_bytes(2, 'big') + msg
                        for msg in (b'fixture comment one', b'fixture comment two'))
    jpeg.write_bytes(image[:2] + segments + image[2:])
    record = read_batch([jpeg], exiftool)[jpeg]
    keys = {key: value for key, value in record.items() if key.endswith(':Comment')}
    assert set(keys.values()) == {'fixture comment one', 'fixture comment two'}
    assert any(':Copy' in key for key in keys)


def test_exiftool_batch_continues_when_neighbor_missing(jpeg, exiftool):
    missing = jpeg.parent / 'mất ảnh.jpg'
    results = read_batch([jpeg, missing], exiftool)
    assert field(results[jpeg], 'ImageWidth') == 8
    assert results[missing] is None or any(key.endswith(':Error') for key in results[missing])


def test_sparse_metadata_and_gps_utc():
    assert missing_ratio({}) == 1
    assert gps_valid({}) is None
    record = {'EXIF:ExifIFD:DateTimeOriginal': '2026:12:14 17:40:00',
              'EXIF:GPS:GPSDateStamp': '2026:12:14', 'EXIF:GPS:GPSTimeStamp': '10:40:00'}
    assert gps_capture_diff(record) is None
    record['EXIF:ExifIFD:OffsetTimeOriginal'] = '+07:00'
    assert gps_capture_diff(record) == 0


def test_exiftool_timeout(monkeypatch):
    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired('exiftool', 1)

    monkeypatch.setattr(exiftool_reader.subprocess, 'run', timeout)
    with pytest.raises(ExifToolError, match='quá hạn'):
        exiftool_reader.run_tool('exiftool', [], 1)
