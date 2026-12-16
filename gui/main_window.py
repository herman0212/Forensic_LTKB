"""Giao diện desktop PySide6 của Forensic_LTKB."""

import json
import os
import sys
from pathlib import Path

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QFont, QFontDatabase, QPixmap
from PySide6.QtWidgets import (QApplication, QComboBox, QFileDialog, QFormLayout, QHBoxLayout, QHeaderView,
                               QLabel, QLineEdit, QListWidget, QMainWindow, QPushButton, QProgressBar, QSplitter,
                               QStackedWidget, QTabWidget, QTableWidget, QTableWidgetItem, QTextBrowser,
                               QVBoxLayout, QWidget)

from main import (EVIDENCE, V2_EVIDENCE, V3_EVIDENCE, active_model, analyze_images,
                  conclusion, export_json, export_pdf, v2_available, v3_available)

STYLE = '''
QWidget { font-family: Arial; font-size: 13px; }
QMainWindow, QWidget#root { background: #f1f5f9; color: #142739; }
QLabel#brand { color:#0c3956; font-size: 29px; font-weight: 700; }
QLabel#subtitle { color:#4e657a; font-size: 13px; padding:0 0 8px; }
QLabel#status { color:#264a5c; padding:10px 12px; background:#e0eef0; border-radius:6px; }
QLabel#preview { background:#102630; color:#d3e3ea; border-radius:8px; }
QPushButton { background:#ffffff; color:#14435d; padding:8px 12px; border:1px solid #bdcbd5; border-radius:5px; }
QPushButton:hover { background:#ddedf0; }
QPushButton#primary { background:#155e69; color:#ffffff; border:1px solid #155e69; font-weight:600; }
QPushButton:disabled { color:#80909b; background:#e5ebef; border-color:#d3dee4; }
QTabWidget::pane { background:#ffffff; border:1px solid #c9d7e1; border-radius:6px; }
QTabBar::tab { padding:10px 18px; background:#e2eaf1; color:#33556a; margin-right:3px; }
QTabBar::tab:selected { background:#155e69; color:white; }
QHeaderView::section { background:#e7eff5; color:#18465b; padding:6px; border:none; font-weight:600; }
QListWidget, QTableWidget, QTextBrowser, QLineEdit, QComboBox { background:#ffffff; border:1px solid #cbd9e1; }
QTableWidget { gridline-color:#e4eef3; alternate-background-color:#f4f8fa; }
QLineEdit, QComboBox { padding:5px; }
QProgressBar { border:1px solid #c7d6de; border-radius:4px; background:#edf3f6; text-align:center; }
QProgressBar::chunk { background:#4da89a; }
'''


class AnalysisThread(QThread):
    changed = Signal(int, int)
    result = Signal(object)
    failed = Signal(str)

    def __init__(self, files, model_name, parent=None):
        super().__init__(parent)
        self.files = files
        self.model_name = model_name

    def run(self):
        try:
            try:
                bundle = active_model(self.model_name)
            except (ValueError, OSError, KeyError):
                bundle = None
            self.result.emit(analyze_images(self.files, bundle, progress=self.changed.emit))
        except Exception as error:
            self.failed.emit(str(error))


def widget_with_layout(layout_type=QVBoxLayout):
    widget = QWidget()
    layout = layout_type(widget)
    layout.setContentsMargins(14, 14, 14, 14)
    layout.setSpacing(9)
    return widget, layout


def table(headers):
    grid = QTableWidget(0, len(headers))
    grid.setHorizontalHeaderLabels(headers)
    grid.setAlternatingRowColors(True)
    grid.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    grid.verticalHeader().hide()
    grid.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
    grid.horizontalHeader().setStretchLastSection(True)
    return grid


def populate(grid, rows):
    grid.setRowCount(len(rows))
    for index, values in enumerate(rows):
        for col, value in enumerate(values):
            cell = QTableWidgetItem('—' if value is None else str(value))
            cell.setToolTip(cell.text())
            grid.setItem(index, col, cell)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle('Forensic_LTKB – Image Metadata Forensics')
        self.resize(1270, 820)
        self.setMinimumSize(940, 690)
        self.setStyleSheet(STYLE)
        self.files, self.output, self.worker = [], None, None
        self.metadata = {}
        self.pixmap = QPixmap()
        root, layout = widget_with_layout()
        root.setObjectName('root')
        self.setCentralWidget(root)
        title = QLabel('Forensic_LTKB')
        title.setObjectName('brand')
        subtitle = QLabel('Điều tra metadata JPEG bằng ExifTool, SHA-256 và Isolation Forest')
        subtitle.setObjectName('subtitle')
        layout.addWidget(title)
        layout.addWidget(subtitle)
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs, 1)
        self.overview()
        self.metadata_tab()
        self.model_tab()
        self.integrity_tab()
        self.experiment_tab()
        self.status = QLabel('Chọn JPEG để bắt đầu.')
        self.status.setWordWrap(True)
        self.status.setObjectName('status')
        layout.addWidget(self.status)

    def overview(self):
        tab, layout = widget_with_layout()
        bar = QHBoxLayout()
        self.pick = QPushButton('Chọn ảnh JPEG')
        self.pick.clicked.connect(self.pick_images)
        self.run_button = QPushButton('Phân tích')
        self.run_button.setObjectName('primary')
        self.run_button.setEnabled(False)
        self.run_button.clicked.connect(self.start_analysis)
        self.model_select = QComboBox()
        if v2_available():
            self.model_select.addItem('IF-V2 · ngưỡng Validation', 'IF-V2')
        if v3_available():
            self.model_select.addItem('IF-V3 · thực nghiệm', 'IF-V3')
        self.model_select.addItem('V1 · cấu hình đã nghiệm thu', 'V1')
        for name in ('IF-BASELINE', 'IF-METADATA', 'IF-ENHANCED'):
            self.model_select.addItem(name, name)
        for button in (self.pick, self.run_button, QLabel('Cấu hình'), self.model_select):
            bar.addWidget(button)
        bar.addStretch(1)
        self.json_button = QPushButton('Xuất JSON')
        self.pdf_button = QPushButton('Xuất PDF')
        for button, kind in ((self.json_button, 'json'), (self.pdf_button, 'pdf')):
            button.setEnabled(False)
            button.clicked.connect(lambda checked=False, k=kind: self.export(k))
            bar.addWidget(button)
        layout.addLayout(bar)
        self.progress = QProgressBar()
        self.progress.setFormat('%v / %m ảnh')
        self.progress.setRange(0, 1)
        layout.addWidget(self.progress)
        split = QSplitter(Qt.Orientation.Horizontal)
        self.queue = QListWidget()
        self.queue.currentRowChanged.connect(self.show_row)
        split.addWidget(self.queue)
        panel, pl = widget_with_layout()
        self.preview = QLabel('Xem trước JPEG')
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setMinimumSize(380, 320)
        self.preview.setObjectName('preview')
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        pl.addWidget(self.preview, 1)
        pl.addWidget(self.summary)
        split.addWidget(panel)
        split.setSizes([290, 850])
        layout.addWidget(split, 1)
        self.tabs.addTab(tab, 'Tổng quan')

    def metadata_tab(self):
        tab, layout = widget_with_layout()
        bar = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText('Tìm tên thẻ hoặc giá trị')
        self.groups = QComboBox()
        self.groups.addItem('Mọi nhóm')
        self.search.textChanged.connect(self.filter_metadata)
        self.groups.currentTextChanged.connect(self.filter_metadata)
        bar.addWidget(self.search, 1)
        bar.addWidget(self.groups)
        toggle = QPushButton('Bảng / JSON gốc')
        toggle.clicked.connect(lambda: self.meta_stack.setCurrentIndex(1 - self.meta_stack.currentIndex()))
        bar.addWidget(toggle)
        layout.addLayout(bar)
        self.meta_stack = QStackedWidget()
        self.meta_table = table(['Nhóm', 'Thẻ', 'Giá trị'])
        self.raw_json = QTextBrowser()
        self.meta_stack.addWidget(self.meta_table)
        self.meta_stack.addWidget(self.raw_json)
        layout.addWidget(self.meta_stack)
        self.tabs.addTab(tab, 'Metadata')

    def model_tab(self):
        from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
        from matplotlib.figure import Figure
        tab, layout = widget_with_layout()
        self.score_label = QLabel('Kết quả sẽ xuất hiện sau phân tích.')
        self.score_label.setWordWrap(True)
        layout.addWidget(self.score_label)
        self.figure = Figure(figsize=(7, 1.9), layout='constrained', facecolor='#f6fafb')
        self.canvas = FigureCanvasQTAgg(self.figure)
        self.canvas.setMaximumHeight(210)
        layout.addWidget(self.canvas)
        self.feature_table = table(['Đặc trưng', 'Giá trị', 'Tham chiếu Train'])
        self.rule_table = table(['Mã', 'Nhóm', 'Trạng thái', 'Giải thích'])
        layout.addWidget(self.feature_table, 2)
        layout.addWidget(self.rule_table, 1)
        self.tabs.addTab(tab, 'Isolation Forest')

    def integrity_tab(self):
        tab, layout = widget_with_layout()
        self.integrity = table(['Mốc kiểm tra', 'Kết quả'])
        layout.addWidget(self.integrity)
        self.tabs.addTab(tab, 'Tính toàn vẹn')

    def experiment_tab(self):
        tab, layout = widget_with_layout()
        self.experiment_summary = QLabel()
        self.experiment_summary.setWordWrap(True)
        self.experiment_table = table(['Cấu hình', 'Số đặc trưng', 'Precision', 'Recall', 'F1', 'FPR', 'ROC-AUC', 'TN / FP / FN / TP'])
        self.scenario_table = table(['Kịch bản', 'Số ảnh', 'Recall'])
        layout.addWidget(self.experiment_summary)
        layout.addWidget(self.experiment_table, 1)
        layout.addWidget(self.scenario_table, 1)
        try:
            path = V2_EVIDENCE / 'results.json' if v2_available() else EVIDENCE / 'evaluation/results.json'
            if v3_available():
                path = V3_EVIDENCE / 'evaluation/results.json'
            evidence = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            self.experiment_summary.setText('Chưa có báo cáo thực nghiệm đã chạy.')
        else:
            dataset = evidence['dataset']
            scope = ('Final Test V2' if path.parent == V2_EVIDENCE else 'Final Test V1')
            if 'scope' in evidence:
                scope = ('V3 · Final Test' if evidence['scope'] == 'final_test' else
                         'V3 thực nghiệm · Validation · Final Test chưa sẵn sàng')
            self.experiment_summary.setText(
                scope + ' • ' +
                f"Snapshot {evidence['images']} ảnh • Train {dataset['train']} • Validation {dataset['validation']} • "
                f"Test {dataset['test']} • SHA-256 khớp {evidence['integrity']['equal']}/{evidence['integrity']['images']} "
                f"lượt kiểm tra gồm đối chứng")
            def fmt(value):
                return f'{value:.3f}' if value is not None else '—'
            populate(self.experiment_table, [(name, item['feature_count'], *(fmt(item['test'][key])
                     for key in ('precision', 'recall', 'f1', 'fpr', 'roc_auc')),
                     ' / '.join(str(item['test'][key]) for key in ('tn', 'fp', 'fn', 'tp')))
                     for name, item in evidence['models'].items()])
            populate(self.scenario_table, [(name, m['n'], fmt(m['recall'])) for name, m in
                     evidence['models'][evidence['active']]['by_scenario'].items()])
        self.tabs.addTab(tab, 'Thực nghiệm')

    def pick_images(self):
        names, _ = QFileDialog.getOpenFileNames(self, 'Chọn ảnh JPEG', '', 'JPEG (*.jpg *.jpeg *.jpe);;Tất cả tệp (*)')
        if names:
            self.set_files(names)

    def set_files(self, paths):
        self.files = [str(path) for path in dict.fromkeys(Path(value).resolve() for value in paths)]
        self.output = None
        self.queue.clear()
        self.queue.addItems([Path(path).name for path in self.files])
        self.progress.setRange(0, max(1, len(self.files)))
        self.progress.setValue(0)
        self.run_button.setEnabled(bool(self.files))
        self.json_button.setEnabled(False)
        self.pdf_button.setEnabled(False)
        if self.files:
            self.queue.setCurrentRow(0)

    def start_analysis(self):
        if not self.files or self.worker:
            return
        self.pick.setEnabled(False)
        self.run_button.setEnabled(False)
        self.json_button.setEnabled(False)
        self.pdf_button.setEnabled(False)
        self.status.setText('Đang kiểm tra JPEG, đọc metadata và đối chiếu SHA-256…')
        self.progress.setValue(0)
        self.worker = AnalysisThread(self.files, self.model_select.currentData(), self)
        self.worker.changed.connect(lambda value, total: self.progress.setValue(value))
        self.worker.result.connect(self.receive)
        self.worker.failed.connect(self.status.setText)
        self.worker.finished.connect(self.thread_finished)
        self.worker.start()

    def receive(self, output):
        self.output = output
        self.json_button.setEnabled(bool(output['results']))
        self.pdf_button.setEnabled(bool(output['results']))
        good = sum(row['status'] == 'success' for row in output['results'])
        self.status.setText(f'Hoàn tất {good}/{len(output["results"])} ảnh đủ điều kiện. '
                            f'Thời gian {output["elapsed"]:.2f} giây.')
        self.show_row(self.queue.currentRow())

    def thread_finished(self):
        self.worker.deleteLater()
        self.worker = None
        self.pick.setEnabled(True)
        self.run_button.setEnabled(bool(self.files))

    def closeEvent(self, event):
        if self.worker and self.worker.isRunning():
            self.status.setText('Đang phân tích. Vui lòng đợi tác vụ kết thúc trước khi đóng.')
            event.ignore()
        else:
            super().closeEvent(event)

    def show_row(self, index):
        if not 0 <= index < len(self.files):
            return
        import html
        path = Path(self.files[index])
        self.pixmap = QPixmap(str(path))
        if self.pixmap.isNull():
            self.preview.setText('Không đọc được ảnh xem trước')
        else:
            self.preview.setPixmap(self.pixmap.scaled(self.preview.size(), Qt.AspectRatioMode.KeepAspectRatio,
                                                     Qt.TransformationMode.SmoothTransformation))
        row = self.output['results'][index] if self.output else None
        if not row:
            self.summary.setText(f'{html.escape(path.name)} • Chờ phân tích')
            self.metadata = {}
            self.filter_metadata()
            self.raw_json.clear()
            self.score_label.setText('Chờ phân tích ảnh đã chọn.')
            for grid in (self.feature_table, self.rule_table, self.integrity):
                populate(grid, [])
            self.figure.clear()
            self.canvas.draw_idle()
            return
        self.summary.setText(f"{html.escape(path.name)} • {row.get('file_size', '—')} byte • "
                             f"{row['format']}<br>{conclusion(row)}<br>{html.escape(' | '.join(row['errors']))}")
        self.metadata = row['metadata']
        self.groups.blockSignals(True)
        self.groups.clear()
        self.groups.addItems(['Mọi nhóm'] + sorted({key.partition(':')[0] for key in self.metadata if ':' in key}))
        self.groups.blockSignals(False)
        self.raw_json.setPlainText(json.dumps(self.metadata, ensure_ascii=False, indent=2))
        self.filter_metadata()
        model = row['model']
        self.figure.clear()
        if model:
            profile = model.get('reference_profile')
            reference = f"Hồ sơ {profile['level']} · {profile['samples']} họ Train" if profile else ''
            mode = 'Chế độ thực nghiệm · ' if model.get('experimental') else ''
            self.score_label.setText(f"{model['model']} • {model['count']} cột • Điểm {model['anomaly_score']:.4f} • "
                                     f"Ngưỡng {model['threshold']:.4f} • {conclusion(row)}\n"
                                     f"Dấu hiệu thống kê: {' | '.join(model['differences']) or '—'}\n"
                                     f"Biến thiếu: {', '.join(model['missing']) or '—'}\n"
                                     f"{mode}{reference}\nFPR Validation: {model.get('validation_fpr', '—')}")
            axis = self.figure.add_subplot()
            axis.hist(model['train_scores'], bins=15, color='#65a6a2', label='Train')
            axis.axvline(model['threshold'], color='#cf7329', label='Ngưỡng')
            axis.axvline(model['anomaly_score'], color='#152c4a', label='Ảnh đang xem')
            axis.set_xlabel('Điểm ngoại lệ')
            axis.legend(loc='best', fontsize=7)
        else:
            self.score_label.setText(conclusion(row))
        self.canvas.draw_idle()
        populate(self.feature_table, [(item['name'], item['value'], item['reference'])
                                      for item in model['features']] if model else [])
        state = {'valid': 'Hợp lệ', 'missing': 'Thiếu dữ liệu', 'insufficient': 'Chưa đủ căn cứ', 'conflict': 'Mâu thuẫn'}
        populate(self.rule_table, [(rule['code'], rule['group'], state[rule['status']], rule['explanation'])
                                   for rule in row['rules']])
        populate(self.integrity, [('SHA-256 trước', row['sha256_before']), ('SHA-256 sau', row['sha256_after']),
                                  ('Đối chiếu', row['integrity']), ('Thời điểm', row['time']),
                                  *[(key, f'{val:.4f} giây') for key, val in row['timings'].items()],
                                  ('Cảnh báo', ' | '.join(row['errors']) or '—')])

    def filter_metadata(self):
        text = self.search.text().casefold()
        desired = self.groups.currentText()
        rows = []
        for key, value in sorted(self.metadata.items()):
            group, _, tag = key.partition(':')
            if desired not in ('Mọi nhóm', group):
                continue
            if text in f'{key} {value}'.casefold():
                rows.append((group, tag or key, value))
        populate(self.meta_table, rows)

    def export(self, kind):
        if not self.output:
            return
        name, _ = QFileDialog.getSaveFileName(self, f'Xuất {kind.upper()}', f'forensic_report.{kind}',
                                              f'{kind.upper()} (*.{kind})')
        if name:
            try:
                (export_json if kind == 'json' else export_pdf)(name, self.output)
                self.status.setText(f'Đã xuất báo cáo {kind.upper()}.')
            except (OSError, ValueError) as error:
                self.status.setText(f'Không xuất được báo cáo: {str(error)}')


def setup_font(app):
    fonts = Path(os.environ.get('WINDIR', r'C:\Windows')) / 'Fonts'
    family = None
    for filename in ('arial.ttf', 'arialbd.ttf'):
        font_id = QFontDatabase.addApplicationFont(str(fonts / filename))
        names = QFontDatabase.applicationFontFamilies(font_id)
        if names:
            family = names[0]
    app.setFont(QFont(family or 'Arial', 10))


def run_gui():
    app = QApplication(sys.argv[:1])
    setup_font(app)
    window = MainWindow()
    window.show()
    return app.exec()

