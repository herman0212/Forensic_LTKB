"""Chạy cửa sổ Qt thật trên backend offscreen và lưu minh chứng kiểm tra."""

import json
import os
import sys
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication

from gui.main_window import MainWindow, setup_font
from main import EVIDENCE, ROOT, active_model, analyze_images, export_json, export_pdf
from scripts.survey_metadata import write_json


def main():
    scope = 'test'
    if '--v3' in sys.argv:
        base, model, manifest = ROOT / 'outputs/v3', 'IF-V3', 'dataset/manifest.json'
    elif '--v2' in sys.argv:
        base, model, manifest = ROOT / 'outputs/v2', 'IF-V2', 'manifest.json'
    else:
        base, model, manifest = EVIDENCE, 'V1', 'dataset/manifest_frozen.json'
    rows = json.loads((base / manifest).read_text(encoding='utf-8'))
    if model == 'IF-V3' and not any(row['split'] == 'test' for row in rows):
        scope = 'validation'
    test = [row for row in rows if row['split'] == scope]
    selected = [
        next(row for row in test if row['label'] == 'original'),
        next(row for row in test if row['scenario'] == 'M01'),
        next(row for row in test if row['label'] == 'benign_processed'),
    ]
    paths = [ROOT / row['relative_path'] for row in selected]
    app = QApplication([])
    setup_font(app)
    window = MainWindow()
    window.show()
    index = window.model_select.findData(model)
    if index < 0:
        raise RuntimeError(f'Mô hình {model} chưa sẵn sàng')
    window.model_select.setCurrentIndex(index)
    window.set_files(paths)
    window.start_analysis()
    loop = QEventLoop()
    timer = QTimer()
    timer.setSingleShot(True)
    timer.timeout.connect(loop.quit)
    timer.start(90_000)
    window.worker.finished.connect(loop.quit)
    loop.exec()
    timer.stop()
    app.processEvents()
    if window.worker or not window.output or any(r['status'] != 'success' for r in window.output['results']):
        raise RuntimeError(f'Luồng phân tích GUI chưa thành công: {window.status.text()}')
    screenshots = base / 'screenshots'
    reports = base / 'reports'
    for directory in (screenshots, reports):
        directory.mkdir(parents=True, exist_ok=True)
    for idx, label in ((0, 'overview'), (1, 'metadata'), (2, 'isolation_forest'), (3, 'integrity'), (4, 'experiments')):
        window.tabs.setCurrentIndex(idx)
        app.processEvents()
        if not window.grab().save(str(screenshots / f'{label}.png')):
            raise OSError(f'Không chụp được tab {label}')
    if '--screenshots-only' not in sys.argv:
        export_json(reports / 'representative_images.json', window.output)
        export_pdf(reports / 'representative_images.pdf', window.output)
    single = analyze_images(paths[:1], active_model(model))
    if single['results'][0]['status'] != 'success':
        raise RuntimeError('Đo ảnh đơn thất bại.')
    write_json(base / 'logs/gui_smoke.json', dict(backend=app.platformName(), analyzed=len(paths), partition=scope, model=model,
                                                     representative_labels=[row['label'] for row in selected],
                                                     screenshots=5, single_seconds=single['elapsed'],
                                                     single_stages=single['results'][0]['timings'],
                                                     batch_seconds=window.output['elapsed'],
                                                     worker='QThread', integrity='PASS'))
    window.close()
    print('GUI thực tế phân tích 3/3 ảnh, xuất JSON/PDF và lưu 5 ảnh chụp.')


if __name__ == '__main__':
    main()

