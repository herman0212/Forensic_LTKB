import os
from pathlib import Path
import shutil

import pytest

from core import isolation_forest as isolation
from core.exiftool import check_metadata_consistency
from core.sha256 import sha256_file, verify_integrity
from main import analyze_images, export_json, export_pdf
from forensic_support.demo_profile import load_fp

FIXTURE = Path(__file__).parent / 'fixtures/minimal.jpg'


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


def test_preprocessing_preserves_saved_order_and_missing_values():
    preprocessor = {
        'schema': [
            {'name': 'iso', 'kind': 'numeric', 'median': 4.0, 'indicator': True},
            {'name': 'lens_model', 'kind': 'frequency', 'frequency': {'B': 1/3}},
        ],
        'order': ['iso', 'iso__missing', 'lens_model'],
    }
    matrix = isolation.preprocess_features([
        {'lens_model': 'C', 'iso': float('inf')},
        {'iso': 999999, 'lens_model': 'B'},
    ], preprocessor)
    assert matrix.tolist() == [[4.0, 1.0, 0.0], [999999.0, 0.0, 1/3]]


def test_model_round_trip_is_trusted_and_reproducible(tmp_path, monkeypatch):
    from forensic_support.demo_profile import FP_MODEL

    sealed = load_fp()
    monkeypatch.setattr(isolation, 'MODEL_ROOT', tmp_path)
    model = tmp_path / FP_MODEL.name
    shutil.copyfile(FP_MODEL, model)
    shutil.copyfile(FP_MODEL.with_suffix('.json'), model.with_suffix('.json'))
    active = isolation.load_model(model)
    result, = analyze_images([FIXTURE], active | {'fp_seal': sealed['fp_seal']})['results']
    baseline, = analyze_images([FIXTURE], sealed)['results']
    assert result['status'] == 'success'
    assert result['model']['anomaly_score'] == baseline['model']['anomaly_score']
    with model.open('ab') as stream:
        stream.write(b'mismatch')
    with pytest.raises(ValueError, match='SHA-256'):
        isolation.load_model(model)


def test_analysis_batch_with_unicode_and_formats(tmp_path):
    good = tmp_path / 'ảnh đầu vào.jpg'
    invalid = tmp_path / 'ảnh lỗi.jpg'
    shutil.copyfile(FIXTURE, good)
    invalid.write_bytes(b'not jpeg')
    output = analyze_images([good, invalid], load_fp())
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


def test_changed_copy_detected_after_reader_exception(tmp_path, monkeypatch):
    import main
    image = tmp_path / 'copy.jpg'
    shutil.copyfile(FIXTURE, image)
    def mutate(*args):
        with image.open('ab') as stream:
            stream.write(b'x')
        raise ValueError('test after source mutation')
    monkeypatch.setattr(main, 'extract_metadata_batch', mutate)
    result = analyze_images([image], load_fp())['results'][0]
    assert result['integrity'] == 'FAIL' and result['status'] == 'error'


def test_report_exports_json_pdf(tmp_path):
    import json
    from pypdf import PdfReader
    result = analyze_images([FIXTURE], load_fp())
    j, p = tmp_path / 'report.json', tmp_path / 'report.pdf'
    export_json(j, result)
    export_pdf(p, result)
    assert json.loads(j.read_text(encoding='utf-8'))['results'][0]['status'] == 'success'
    assert 'tính toàn vẹn' in PdfReader(p).pages[0].extract_text().casefold()
    sibling = tmp_path / 'source.json'
    shutil.copyfile(FIXTURE, sibling)
    protected = analyze_images([sibling], load_fp())
    expected = sha256_file(sibling)
    with pytest.raises(ValueError, match='ảnh nguồn'):
        export_json(sibling, protected)
    assert sha256_file(sibling) == expected


def test_gui_thread_real_image():
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    from PySide6.QtCore import QEventLoop, QTimer
    from PySide6.QtGui import QPalette
    from PySide6.QtWidgets import QApplication
    from gui import main_window
    app = QApplication.instance() or QApplication([])
    main_window.setup_appearance(app)
    window = main_window.MainWindow()
    window.show()
    app.processEvents()
    role = QPalette.ColorRole
    assert window.summary.palette().color(role.WindowText).name() == '#142739'
    assert window.score_label.palette().color(role.WindowText).name() == '#142739'
    for widget in (window.queue, window.meta_table, window.raw_json, window.search,
                   window.groups, window.groups.view(), window.feature_table, window.rule_table, window.integrity):
        palette = widget.palette()
        assert palette.color(role.Base).name() == '#ffffff'
        assert palette.color(role.Text).name() == '#142739'
        assert palette.color(role.Highlight).name() == '#155e69'
        assert palette.color(role.HighlightedText).name() == '#ffffff'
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

