import os
from pathlib import Path
import shutil

import numpy as np
import pytest

from core import isolation_forest as isolation
from core.exiftool import check_metadata_consistency
from core.sha256 import sha256_file, verify_integrity
from main import analyze_images, export_json, export_pdf

FIXTURE = Path(__file__).parent / 'fixtures/minimal.jpg'


@pytest.fixture
def bundle():
    rows = [dict(file_size=100+i, image_width=8+i, image_height=8+i) for i in range(16)]
    result = isolation.train_model(rows, isolation.BASELINE, n_estimators=16)
    result.update(name='fixture-unit-test', threshold=.6)
    return result


def test_hash_detects_change_large_file_and_missing(tmp_path):
    p = tmp_path / 'dữ liệu có dấu.bin'
    p.write_bytes(b'x' * 3_010_000)
    before = sha256_file(p)
    with p.open('ab') as stream:
        stream.write(b'y')
    assert verify_integrity(before, sha256_file(p)) == 'FAIL'
    assert verify_integrity(before, None) == 'UNVERIFIED'
    with pytest.raises(FileNotFoundError):
        sha256_file(tmp_path / 'absent')


@pytest.mark.parametrize('raw, state', [
    ({}, 'missing'),
    ({'EXIF:GPS:GPSLatitude': 190, 'EXIF:GPS:GPSLongitude': 22,
      'EXIF:GPS:GPSLatitudeRef': 'N', 'EXIF:GPS:GPSLongitudeRef': 'E'}, 'conflict'),
    ({'EXIF:GPS:GPSLatitude': 10, 'EXIF:GPS:GPSLongitude': 22,
      'EXIF:GPS:GPSLatitudeRef': 'N', 'EXIF:GPS:GPSLongitudeRef': 'E'}, 'valid'),
])
def test_metadata_rules(raw, state):
    rules = {r['code']: r for r in check_metadata_consistency(
        dict(raw, **{'EXIF:IFD0:Software': 'Image Editor', 'EXIF:ExifIFD:DateTimeOriginal': '2021:03:07 13:29:10'}))}
    assert rules['G01']['status'] == state
    assert rules['G04']['status'] == rules['T04']['status'] == 'insufficient'
    assert rules['S01']['status'] == 'valid'


def test_explicit_timezones_allow_chronology():
    rules = {r['code']: r for r in check_metadata_consistency(
        {'EXIF:ExifIFD:DateTimeOriginal': '2021:03:07 13:29:10',
         'EXIF:ExifIFD:OffsetTimeOriginal': '+07:00', 'EXIF:IFD0:ModifyDate': '2021:03:07 09:29:10',
         'EXIF:ExifIFD:OffsetTime': '+07:00'})}
    assert rules['T04']['status'] == 'conflict'


def test_train_only_median_frequency_and_order():
    pre = isolation.fit_preprocessor([{'iso': 2, 'lens_model': 'A'}, {'iso': float('nan'), 'lens_model': 'A'},
                                      {'iso': 6, 'lens_model': 'B'}], ['iso', 'lens_model'])
    assert pre['order'] == ['iso', 'iso__missing', 'lens_model']
    matrix = isolation.preprocess_features([{'lens_model': 'C', 'iso': float('inf')},
                                           dict(iso=999999, lens_model='B')], pre)
    assert matrix.tolist() == [[4.0, 1.0, .0], [999999.0, 0.0, 1/3]]


def test_model_round_trip_is_trusted_and_reproducible(bundle, tmp_path, monkeypatch):
    import json
    monkeypatch.setattr(isolation, 'MODEL_ROOT', tmp_path)
    model = tmp_path / 'model.joblib'
    isolation.save_model(model, bundle)
    model.with_suffix('.json').write_text(json.dumps({'sha256': sha256_file(model)}))
    active = isolation.load_model(model)
    query = [dict(file_size=108, image_width=16, image_height=16)]
    assert np.array_equal(isolation.calculate_anomaly_score(active, query),
                          isolation.calculate_anomaly_score(bundle, query))
    with model.open('ab') as stream:
        stream.write(b'mismatch')
    with pytest.raises(ValueError, match='SHA-256'):
        isolation.load_model(model)


def test_analysis_batch_with_unicode_and_formats(tmp_path, bundle):
    good = tmp_path / 'ảnh đầu vào.jpg'
    invalid = tmp_path / 'ảnh lỗi.jpg'
    shutil.copyfile(FIXTURE, good)
    invalid.write_bytes(b'not jpeg')
    output = analyze_images([good, invalid], bundle)
    ok, bad = output['results']
    assert ok['status'] == 'success' and ok['sha256_before'] == ok['sha256_after']
    assert bad['format'] == 'INVALID' and bad['status'] == 'error'
    assert bad['sha256_before'] == bad['sha256_after'] != None


def test_missing_model_and_exiftool_still_measure_integrity(tmp_path):
    p = tmp_path / 'ảnh thử.jpg'
    shutil.copyfile(FIXTURE, p)
    row = analyze_images([p], None)['results'][0]
    assert row['status'] == 'error' and row['integrity'] == 'PASS'
    row = analyze_images([p], None, str(tmp_path / 'missing.exe'))['results'][0]
    assert row['status'] == 'error' and row['integrity'] == 'PASS'
    assert any('ExifTool' in warning for warning in row['errors'])


def test_changed_copy_detected_after_reader_exception(tmp_path, bundle, monkeypatch):
    import main
    image = tmp_path / 'copy.jpg'
    shutil.copyfile(FIXTURE, image)
    def mutate(*args):
        with image.open('ab') as stream:
            stream.write(b'x')
        raise ValueError('test after source mutation')
    monkeypatch.setattr(main, 'extract_metadata_batch', mutate)
    result = analyze_images([image], bundle)['results'][0]
    assert result['integrity'] == 'FAIL' and result['status'] == 'error'


def test_report_exports_json_pdf(tmp_path, bundle):
    import json
    from pypdf import PdfReader
    result = analyze_images([FIXTURE], bundle)
    j, p = tmp_path / 'report.json', tmp_path / 'report.pdf'
    export_json(j, result)
    export_pdf(p, result)
    assert json.loads(j.read_text(encoding='utf-8'))['results'][0]['status'] == 'success'
    assert 'tính toàn vẹn' in PdfReader(p).pages[0].extract_text().casefold()


def test_gui_thread_real_image(bundle, monkeypatch):
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    from PySide6.QtCore import QEventLoop, QTimer
    from PySide6.QtWidgets import QApplication
    from gui import main_window
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(main_window, 'active_model', lambda _: bundle)
    window = main_window.MainWindow()
    window.set_files([FIXTURE])
    window.start_analysis()
    loop, timer = QEventLoop(), QTimer()
    timer.setSingleShot(True)
    timer.timeout.connect(loop.quit)
    timer.start(20000)
    window.worker.finished.connect(loop.quit)
    loop.exec()
    app.processEvents()
    assert window.output['results'][0]['integrity'] == 'PASS'
    assert window.output['results'][0]['status'] == 'success'
    window.close()

