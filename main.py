"""Điều phối phân tích JPEG chỉ đọc, xuất báo cáo và khởi động giao diện."""

import argparse
import json
import os
from datetime import datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import perf_counter
from xml.sax.saxutils import escape

from core.exiftool import (LIMIT, ExifToolError, executable_path,
                           extract_metadata_batch, validate_readable_jpeg, version)
from core.sha256 import sha256_file, verify_integrity
from forensic_support.demo_profile import LEVELS, evaluate_fp, load_fp, policy_notes

ROOT = Path(__file__).resolve().parent


def analyze_images(paths, bundle, executable=None, progress=None):
    """Giữ hash cuối trong finally, kể cả khi đọc metadata hoặc dự đoán thất bại."""
    files = list(dict.fromkeys(Path(path).resolve() for path in paths))
    results = []
    started = perf_counter()
    for offset in range(0, len(files), 16):
        batch = files[offset:offset + 16]
        data = {path: dict(file=str(path), filename=path.name, time=datetime.now().astimezone().isoformat(),
                           format='UNVERIFIED', sha256_before=None, sha256_after=None, integrity='UNVERIFIED',
                           status='error', errors=[], metadata={}, features={}, model=None,
                           timings={}, limits=LIMIT) for path in batch}
        eligible = []
        try:
            for path, row in data.items():
                try:
                    now = perf_counter()
                    validate_readable_jpeg(path)
                    row['timings']['format'] = perf_counter() - now
                    row['format'] = 'JPEG'
                    row['extension_matches'] = path.suffix.casefold() in {'.jpg', '.jpeg', '.jpe'}
                except (ValueError, OSError, SyntaxError) as error:
                    row['format'] = 'INVALID'
                    row['errors'].append(f'Định dạng: {error}')
                try:
                    now = perf_counter()
                    row['sha256_before'] = sha256_file(path)
                    row['file_size'] = path.stat().st_size
                    row['timings']['sha_before'] = perf_counter() - now
                    if row['format'] == 'JPEG':
                        eligible.append(path)
                except OSError as error:
                    row['errors'].append(f'SHA-256 trước: {error}')
            if eligible:
                try:
                    tool = executable_path(executable)
                    tool_version = version(tool)
                    now = perf_counter()
                    metadata_rows = extract_metadata_batch(eligible, tool)
                    elapsed = (perf_counter() - now) / len(eligible)
                except (ExifToolError, ValueError, OSError) as error:
                    for path in eligible:
                        data[path]['errors'].append(f'ExifTool: {error}')
                    metadata_rows = {}
                for path in eligible:
                    row = data[path]
                    raw = metadata_rows.get(path)
                    if raw is None or any(key.rsplit(':', 1)[-1] == 'Error' for key in raw):
                        if not row['errors']:
                            row['errors'].append('ExifTool không đọc được metadata.')
                        continue
                    row['metadata'] = raw
                    row['exiftool_version'] = tool_version
                    row['timings']['exiftool_per_image_in_batch'] = elapsed
                    try:
                        now = perf_counter()
                        if bundle is None:
                            row['errors'].append('Mô hình V3.1-FP chưa sẵn sàng.')
                            continue
                        row['features'], row['model'] = evaluate_fp(bundle, raw)
                        row['timings']['rules_and_inference'] = perf_counter() - now
                    except Exception as error:
                        row['errors'].append(f'Xử lý đặc trưng hoặc mô hình: {error}')
        finally:
            for path, row in data.items():
                try:
                    now = perf_counter()
                    row['sha256_after'] = sha256_file(path)
                    row['timings']['sha_after'] = perf_counter() - now
                except OSError as error:
                    row['errors'].append(f'SHA-256 sau: {error}')
                row['integrity'] = verify_integrity(row['sha256_before'], row['sha256_after'])
                if row['integrity'] == 'FAIL':
                    row['errors'].append('CẢNH BÁO: byte tệp thay đổi trong lần phân tích.')
                row['status'] = 'success' if row['model'] and row['integrity'] == 'PASS' and not row['errors'] else 'error'
                row['timings']['sum_per_image'] = sum(row['timings'].values())
                results.append(row)
                if progress:
                    progress(len(results), len(files))
    return dict(results=results, elapsed=perf_counter() - started)


def conclusion(row):
    if row['status'] != 'success':
        return 'Cần kiểm tra bổ sung'
    model = row['model']
    if model['alert']:
        return 'Phát hiện dấu hiệu bất thường'
    if model.get('alert_level') == 'information':
        return 'Cần kiểm tra bổ sung'
    return 'Không phát hiện dấu hiệu bất thường'


def _destination(path, suffix, results):
    target = Path(path).resolve()
    if target.suffix.lower() != suffix:
        raise ValueError(f'Đường dẫn xuất phải có đuôi {suffix}.')
    for row in results:
        source = Path(row['file'])
        if target == source or (target.exists() and source.exists() and target.samefile(source)):
            raise ValueError('Không thể xuất báo cáo đè lên ảnh nguồn.')
    target.parent.mkdir(parents=True, exist_ok=True)
    return target


def export_json(path, output):
    target = _destination(path, '.json', output['results'])
    with NamedTemporaryFile(mode='w', dir=target.parent, delete=False, encoding='utf-8') as stream:
        name = Path(stream.name)
        try:
            json.dump(output, stream, ensure_ascii=False, indent=2, allow_nan=False)
        except Exception:
            stream.close()
            name.unlink(missing_ok=True)
            raise
    try:
        name.replace(target)
    finally:
        name.unlink(missing_ok=True)


def export_pdf(path, output):
    from reportlab.lib import colors
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    target = _destination(path, '.pdf', output['results'])
    fonts = Path(os.environ.get('WINDIR', r'C:\Windows')) / 'Fonts'
    for name, filename in [('FL', 'arial.ttf'), ('FLBold', 'arialbd.ttf')]:
        if name not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont(name, str(fonts / filename)))
    styles = {
        'body': ParagraphStyle('body', fontName='FL', fontSize=9, leading=13, textColor=colors.HexColor('#1c2d45'),
                               splitLongWords=1),
        'title': ParagraphStyle('title', fontName='FLBold', fontSize=19, leading=24, textColor=colors.HexColor('#0b4160')),
        'section': ParagraphStyle('section', fontName='FLBold', fontSize=12, leading=16, spaceBefore=9,
                                  textColor=colors.HexColor('#0b4160')),
    }
    def para(value, style='body'):
        return Paragraph(escape(str(value)).replace('\n', '<br/>'), styles[style])

    def table(pairs):
        detail = Table([[para(key), para(value if value is not None else '—')] for key, value in pairs],
                       colWidths=[48*mm, 126*mm], hAlign='LEFT')
        detail.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'TOP'),
                                    ('ROWBACKGROUNDS', (0, 0), (-1, -1), [colors.HexColor('#f3f7fb'), colors.white]),
                                    ('TOPPADDING', (0, 0), (-1, -1), 5), ('BOTTOMPADDING', (0, 0), (-1, -1), 5)]))
        return detail

    story = []
    for index, row in enumerate(output['results']):
        if index:
            story.append(PageBreak())
        model = row['model'] or {}
        reference = model.get('reference_profile')
        model_rows = []
        if model.get('experimental'):
            model_rows.append(('Chế độ', 'Thực nghiệm. Điểm ngoại lệ không phải xác suất giả mạo.'))
        if 'alert_level' in model:
            model_rows.append(('Mức cảnh báo', LEVELS[model['alert_level']]))
        if reference:
            model_rows.append(('Hồ sơ tham chiếu', f"{reference['level']} · {reference['samples']} họ ảnh Train"))
        story.extend([para('Báo cáo điều tra metadata ảnh', 'title'), Spacer(1, 8), para(row['filename']),
                      para('Kết quả và tính toàn vẹn', 'section'),
                      table([('Đường dẫn', row['file']), ('Thời điểm', row['time']),
                             ('Dung lượng / định dạng', f"{row.get('file_size', '—')} byte / {row['format']}"),
                             ('ExifTool', row.get('exiftool_version')), ('Mô hình', model.get('model')), *model_rows,
                             ('Điểm / ngưỡng', f"{model.get('anomaly_score', '—')} / {model.get('threshold', '—')}"),
                             ('Số cột đầu vào', model.get('count')), ('Kết luận', conclusion(row)),
                             ('SHA-256 trước', row.get('sha256_before')), ('SHA-256 sau', row.get('sha256_after')),
                             ('Toàn vẹn', row['integrity'])]), para('Metadata quan trọng', 'section')])
        keys = {'Make', 'Model', 'LensModel', 'DateTimeOriginal', 'CreateDate', 'ModifyDate', 'OffsetTimeOriginal',
                'GPSLatitude', 'GPSLongitude', 'GPSAltitude', 'Software', 'CreatorTool', 'ISO', 'ExposureTime', 'FNumber'}
        important = [(key, value) for key, value in row['metadata'].items() if key.rsplit(':', 1)[-1] in keys]
        story.append(table(important or [('Metadata', 'Chưa có giá trị thuộc nhóm báo cáo')]))
        story.extend([para('Đặc trưng, cảnh báo và dữ liệu thiếu', 'section'),
                      para('Phân cấp V3.1-FP: ' + (' | '.join(reason for _, _, reason in policy_notes(model)) or '—')),

                      para('Khác biệt thống kê: ' + ' | '.join(model.get('differences', []))),
                      para('Biến thiếu: ' + ', '.join(model.get('missing', []))),
                      para('Lỗi xử lý: ' + ' | '.join(row['errors']))])
        if model.get('features'):
            story.append(table([(item['name'], f"{item['value']} | Train {item['reference']}")
                                for item in model['features']]))
        story.extend([para('Giới hạn', 'section'), para(row['limits'])])
    if not story:
        raise ValueError('Không có ảnh để xuất báo cáo.')

    def footer(canvas, doc):
        canvas.setStrokeColor(colors.HexColor('#c9d7e2'))
        canvas.line(18*mm, 14*mm, 192*mm, 14*mm)
        canvas.setFont('FL', 8)
        canvas.setFillColor(colors.HexColor('#476174'))
        canvas.drawString(18*mm, 9*mm, 'Forensic_LTKB • Image Metadata Forensics')
        canvas.drawRightString(192*mm, 9*mm, f'Trang {doc.page}')

    with NamedTemporaryFile(dir=target.parent, suffix='.pdf', delete=False) as stream:
        temp = Path(stream.name)
    try:
        SimpleDocTemplate(str(temp), pagesize=(210*mm, 297*mm), rightMargin=18*mm, leftMargin=18*mm,
                          topMargin=17*mm, bottomMargin=19*mm, title='Forensic_LTKB').build(
                              story, onFirstPage=footer, onLaterPages=footer)
        temp.replace(target)
    finally:
        temp.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description='Forensic_LTKB – Image Metadata Forensics')
    parser.add_argument('images', nargs='*', type=Path)
    parser.add_argument('--check', action='store_true')
    parser.add_argument('--json', type=Path)
    parser.add_argument('--pdf', type=Path)
    args = parser.parse_args()
    if args.check:
        try:
            load_fp()
            print(f'ExifTool {version(executable_path())} · V3.1-FP')
        except (ExifToolError, ValueError, KeyError, OSError) as error:
            parser.exit(1, f'{error}\n')
        return 0
    if not args.images:
        from gui.main_window import run_gui
        return run_gui()
    try:
        bundle = load_fp()
    except (KeyError, ValueError, OSError) as error:
        print(f'Mô hình chưa sẵn sàng: {error}')
        bundle = None
    output = analyze_images(args.images, bundle)
    if args.json:
        export_json(args.json, output)
    if args.pdf:
        export_pdf(args.pdf, output)
    for row in output['results']:
        print(row['filename'], row['integrity'], conclusion(row))
    return int(any(row['status'] != 'success' for row in output['results']))


if __name__ == '__main__':
    raise SystemExit(main())
