"""Giao diện desktop PySide6 của Forensic_LTKB."""

import json
import os
import sys
from pathlib import Path

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QColor, QFont, QFontDatabase, QPalette, QPixmap
from PySide6.QtWidgets import (QApplication, QComboBox, QFileDialog, QHBoxLayout, QHeaderView,
                               QLabel, QLineEdit, QListWidget, QMainWindow, QPushButton, QProgressBar, QSplitter,
                               QStackedWidget, QTabWidget, QTableWidget, QTableWidgetItem, QTextBrowser,
                               QVBoxLayout, QWidget)

from core.exiftool import field
from forensic_support.demo_profile import LEVELS, load_fp, policy_notes
from main import ROOT, analyze_images, conclusion, export_json, export_pdf

STYLE = '''
QWidget { font-family: Arial; font-size: 13px; }
QMainWindow, QWidget#root { background: palette(window); }
QLabel { color: palette(window-text); }
QLabel#brand { color:#0c3956; font-size: 29px; font-weight: 700; }
QLabel#subtitle { color:#4e657a; font-size: 13px; padding:0 0 8px; }
QLabel#status { color:#264a5c; padding:10px 12px; background:#e0eef0; border-radius:6px; }
QLabel#preview { background:#102630; color:#d3e3ea; border-radius:8px; }
QPushButton { background:#ffffff; color:#14435d; padding:8px 12px; border:1px solid #bdcbd5; border-radius:5px; }
QPushButton:hover { background:#ddedf0; }
QPushButton#primary { background:#155e69; color:#ffffff; border:1px solid #155e69; font-weight:600; }
QPushButton:disabled { color:#526577; background:#e5ebef; border-color:#d3dee4; }
QTabWidget::pane { background:#ffffff; border:1px solid #c9d7e1; border-radius:6px; }
QTabBar::tab { padding:10px 18px; background:#e2eaf1; color:#33556a; margin-right:3px; }
QTabBar::tab:selected { background:#155e69; color:white; }
QHeaderView::section { background:#e7eff5; color:#18465b; padding:6px; border:none; font-weight:600; }
QListWidget, QTableWidget, QTextBrowser, QLineEdit, QComboBox, QComboBox QAbstractItemView {
    background: palette(base);
    color: palette(text);
    selection-background-color: palette(highlight);
    selection-color: palette(highlighted-text);
    border:1px solid #cbd9e1;
}
QTableWidget { gridline-color:#e4eef3; alternate-background-color:palette(alternate-base); }
QLineEdit, QComboBox { padding:5px; }
QProgressBar {
    border:1px solid #c7d6de;
    border-radius:4px;
    background:#edf3f6;
    color:palette(window-text);
    text-align:center;
}
QToolTip { background:#ffffff; color:#142739; border:1px solid #cbd9e1; }
QProgressBar::chunk { background:#4da89a; }
'''


class AnalysisThread(QThread):
    changed = Signal(int, int)
    result = Signal(object)
    failed = Signal(str)

    def __init__(self, files, parent=None):
        super().__init__(parent)
        self.files = files

    def run(self):
        try:
            try:
                bundle = load_fp()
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
        for button in (self.pick, self.run_button):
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
        self.tabs.addTab(tab, 'Dấu hiệu bất thường')

    def integrity_tab(self):
        tab, layout = widget_with_layout()
        self.integrity = table(['Mốc kiểm tra', 'Kết quả'])
        layout.addWidget(self.integrity)
        self.tabs.addTab(tab, 'Tính toàn vẹn')

    def experiment_tab(self):
        tab, layout = widget_with_layout()
        heading = QLabel()
        heading.setWordWrap(True)
        layout.addWidget(heading)
        try:
            evidence = json.loads((ROOT / 'config/experiments.json').read_text(encoding='utf-8'))['independent']
            values = evidence['metrics']
            heading.setText(
                f"<b>Kiểm thử độc lập V3.1-FP</b> · {evidence['total']} JPEG VISION "
                f"thuộc {evidence['families']} họ ảnh")
            matrix = table(['Nhãn thực tế', 'Dự đoán tham chiếu', 'Dự đoán can thiệp'])
            populate(matrix, [('Tham chiếu', f"{values['tn']} (TN)", f"{values['fp']} (FP)"),
                              ('Can thiệp', f"{values['fn']} (FN)", f"{values['tp']} (TP)")])
            for row in range(2):
                for col in (1, 2):
                    shade = '#d9ede8' if row == col - 1 else '#f8e6d7'
                    matrix.item(row, col).setBackground(QColor(shade))
            header = matrix.horizontalHeader()
            header.setStretchLastSection(False)
            header.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
            matrix.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            rows_height = sum(matrix.rowHeight(i) for i in range(2))
            matrix.setFixedHeight(header.sizeHint().height() + rows_height + 16)
            layout.addWidget(matrix)
            metrics = table(['Chỉ số', 'Kết quả'])
            labels = [('precision', 'Precision'), ('recall', 'Recall'), ('f1', 'F1-score'),
                      ('accuracy', 'Accuracy'), ('fpr', 'FPR'), ('balanced_accuracy', 'Balanced Accuracy')]
            rows = [(label, f'{values[key]:.2%}'.replace('.', ',')) for key, label in labels]
            rows.append(('ROC-AUC', f"{values['roc_auc']:.4f}".replace('.', ',')))
            populate(metrics, rows)
            layout.addWidget(metrics)
            note = QLabel(
                'ROC-AUC dựa trên thứ hạng kết hợp luật và điểm Isolation Forest. '
                'Recall 50% tương ứng với 10/20 ảnh can thiệp được phát hiện. '
                'Kết quả hỗ trợ sàng lọc và cần đối chiếu với các bằng chứng khác.')
            note.setWordWrap(True)
            layout.addWidget(note)
        except (OSError, ValueError, KeyError, TypeError):
            heading.setText('Chưa đọc được kết quả kiểm thử độc lập.')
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
        self.worker = AnalysisThread(self.files, self)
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
        device = ' '.join(str(field(self.metadata, key) or '') for key in ('Make', 'Model')).strip()
        time = field(self.metadata, 'DateTimeOriginal')
        latitude = field(self.metadata, 'GPSLatitude', 'GPS')
        longitude = field(self.metadata, 'GPSLongitude', 'GPS')
        location = f'{latitude}, {longitude}' if latitude is not None and longitude is not None else '—'
        context = f'Thiết bị {device or "—"} • Giờ chụp {time or "—"} • GPS {location}'
        self.summary.setText(self.summary.text() + '<br>' + html.escape(context))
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
            mode = LEVELS[model['alert_level']] + ' · ' if 'alert_level' in model else ''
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
        rules = [(code, 'V3.1-FP', category, explanation) for code, category, explanation in policy_notes(model)]
        populate(self.rule_table, rules)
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


def setup_appearance(app):
    app.styleHints().setColorScheme(Qt.ColorScheme.Light)
    app.setStyle('Fusion')

    role = QPalette.ColorRole
    palette = QPalette()
    colors = {
        role.Window: '#f1f5f9',
        role.WindowText: '#142739',
        role.Base: '#ffffff',
        role.AlternateBase: '#f4f8fa',
        role.Text: '#142739',
        role.Button: '#ffffff',
        role.ButtonText: '#14435d',
        role.Highlight: '#155e69',
        role.HighlightedText: '#ffffff',
        role.PlaceholderText: '#526577',
        role.ToolTipBase: '#ffffff',
        role.ToolTipText: '#142739',
        role.Link: '#155e69',
        role.LinkVisited: '#654786',
        role.Accent: '#155e69',
        role.Light: '#ffffff',
        role.Midlight: '#e7eff5',
        role.Mid: '#cbd9e1',
        role.Dark: '#526577',
        role.Shadow: '#142739',
        role.BrightText: '#ffffff',
    }
    for color_role, color in colors.items():
        palette.setColor(color_role, QColor(color))
    for color_role in (role.WindowText, role.Text, role.ButtonText):
        palette.setColor(QPalette.ColorGroup.Disabled, color_role, QColor('#526577'))
    app.setPalette(palette)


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
    app = QApplication.instance() or QApplication(sys.argv[:1])
    setup_appearance(app)
    setup_font(app)
    window = MainWindow()
    window.show()
    return app.exec()
