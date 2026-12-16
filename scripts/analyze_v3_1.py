"""Optional V3.1 analysis application. The sealed V3 launcher remains available."""
import argparse
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from core.exiftool import executable_path,extract_metadata_batch,validate_readable_jpeg,version
from core.isolation_forest import load_model
from core.sha256 import sha256_file
from forensic_support.v3_1 import rule_flag,scores,signals,transform
from scripts.survey_metadata import write_json


def analyze(paths):
    model=load_model(ROOT/'models/v3_1/IF-V3.1.joblib')
    exe=executable_path()
    checks=[]
    for path in dict.fromkeys(Path(name).resolve() for name in paths):
        validate_readable_jpeg(path)
        initial=sha256_file(path)
        try:
            raw=extract_metadata_batch([path],exe)[path]
            if not raw or any(k.endswith(':Error') for k in raw):
                raise ValueError(f'Không đọc được metadata của {path.name}')
            vector,evidence=transform(*signals(raw),model['reference_v31'],model['transformation'])
            score=float(scores(model,[vector])[0])
        finally:
            final=sha256_file(path)
            if final!=initial:
                raise ValueError(f'SHA-256 thay đổi ở {path.name}')
        policies=model['policies']
        selected=policies['selected']
        if_alert=score>=policies['if_only']
        rule=rule_flag(evidence,policies['rules'])
        combined=None if not policies['combined'] else (
            score>=policies['combined_threshold'] or rule_flag(evidence,policies['combined']))
        flagged=score>=model['threshold'] or (selected!='if' and rule_flag(evidence,selected))
        checks.append({'path':str(path),'filename':path.name,'sha256_before':initial,'sha256_after':final,
                       'metadata':raw,'features':{k:vector.get(k) for k in model['preprocessor']['order']},
                       'statistical_score':score,'threshold':model['threshold'],'rule_evidence':evidence,
                       'if_alert':if_alert,'rule_alert':rule,'combined_alert':combined,'selected_alert':flagged})
    return {'model':'IF-V3.1','experimental':True,'exiftool':version(exe),'results':checks}


def gui():
    from PySide6.QtCore import QThread,Signal
    from PySide6.QtWidgets import (QApplication,QFileDialog,QHBoxLayout,QLabel,QMainWindow,
                                   QPlainTextEdit,QPushButton,QVBoxLayout,QWidget)
    class Worker(QThread):
        completed=Signal(object)
        failed=Signal(str)
        def __init__(self,paths,parent):
            super().__init__(parent)
            self.paths=paths
        def run(self):
            try:
                self.completed.emit(analyze(self.paths))
            except (OSError,ValueError,RuntimeError) as error:
                self.failed.emit(str(error))

    class Window(QMainWindow):
        def __init__(self):
            super().__init__()
            self.setWindowTitle('Forensic_LTKB V3.1 · Thực nghiệm')
            self.resize(920,620)
            self.worker=None
            self.report=None
            center=QWidget()
            column=QVBoxLayout(center)
            buttons=QHBoxLayout()
            self.pick=QPushButton('Chọn và phân tích JPEG')
            self.export=QPushButton('Xuất JSON')
            self.export.setEnabled(False)
            self.pick.clicked.connect(self.choose)
            self.export.clicked.connect(self.save)
            buttons.addWidget(self.pick)
            buttons.addWidget(self.export)
            buttons.addStretch()
            self.status=QLabel('Chọn ảnh để xem điểm thống kê và bằng chứng metadata.')
            self.body=QPlainTextEdit()
            self.body.setReadOnly(True)
            column.addLayout(buttons)
            column.addWidget(self.status)
            column.addWidget(self.body)
            self.setCentralWidget(center)
        def choose(self):
            paths,_=QFileDialog.getOpenFileNames(self,'Chọn JPEG','','JPEG (*.jpg *.jpeg *.jpe)')
            if not paths:
                return
            self.pick.setEnabled(False)
            self.export.setEnabled(False)
            self.status.setText('Đang xác minh SHA-256 và phân tích metadata…')
            self.worker=Worker(paths,self)
            self.worker.completed.connect(self.show_report)
            self.worker.failed.connect(self.status.setText)
            self.worker.finished.connect(self.finish)
            self.worker.start()
        def show_report(self,result):
            self.report=result
            output=[]
            for row in result['results']:
                rule=row['rule_evidence']
                output.append(f"{row['filename']}\nĐiểm thống kê {row['statistical_score']:.9f}"
                              f" · Ngưỡng {row['threshold']:.9f}\n"
                              f"Bằng chứng cấu trúc {', '.join(rule['hard']) or '—'}\n"
                              f"Điểm cần đối chiếu ngữ cảnh {', '.join(rule['contextual']) or '—'}\n"
                              f"SHA-256 {row['sha256_after']}")
            self.body.setPlainText('\n\n'.join(output))
            self.status.setText(f"Đã phân tích {len(result['results'])} JPEG.")
            self.export.setEnabled(True)
        def finish(self):
            self.worker.deleteLater()
            self.worker=None
            self.pick.setEnabled(True)
        def save(self):
            destination,_=QFileDialog.getSaveFileName(self,'Xuất báo cáo','forensic_v31.json','JSON (*.json)')
            if destination:
                path=Path(destination)
                if path.suffix.lower()!='.json':
                    path=path.with_suffix('.json')
                write_json(path,self.report)
        def closeEvent(self,event):
            if self.worker and self.worker.isRunning():
                event.ignore()
            else:
                super().closeEvent(event)

    app=QApplication(sys.argv[:1])
    window=Window()
    window.show()
    return app.exec()


if __name__=='__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('images',nargs='*')
    cli.add_argument('--json',type=Path)
    args=cli.parse_args()
    if not args.images:
        raise SystemExit(gui())
    report=analyze(args.images)
    if args.json:
        expected={Path(row['path']).resolve() for row in report['results']}
        if args.json.suffix.lower()!='.json' or args.json.resolve() in expected:
            raise SystemExit('Chọn tệp .json khác đường dẫn ảnh phân tích.')
        write_json(args.json,report)
    else:
        print(json.dumps(report,ensure_ascii=False))
