"""Xác minh JPEG, đọc ExifTool và kiểm tra metadata bằng các luật có căn cứ."""

from datetime import datetime
from pathlib import Path

from PIL import Image

from .exiftool_reader import ExifToolError, executable_path, read_batch, version
from .format_validator import validate_jpeg
from .metadata_survey import field, gps_valid, numeric, timestamp

LIMIT = ('Điểm và cảnh báo phản ánh ngoại lệ hoặc mâu thuẫn metadata trong mô hình thực nghiệm. '
         'Kết quả cần đối chiếu với các chứng cứ khác khi đánh giá nguồn gốc ảnh.')


def validate_readable_jpeg(path):
    validate_jpeg(Path(path))
    with Image.open(path, formats=['JPEG']) as image:
        image.load()


def extract_metadata_batch(paths, executable, timeout=60):
    return read_batch(paths, executable, timeout)


def check_metadata_consistency(record):
    results = []

    def add(code, group, values, condition, status, message, severity='thông tin'):
        results.append(dict(code=code, group=group, fields=list(values), values=values,
                            condition=condition, status=status, severity=severity, explanation=message))

    def get(*tags, group=None):
        return {tag: field(record, tag, group) for tag in tags}

    times = ('DateTimeOriginal', 'CreateDate', 'ModifyDate')
    offsets = ('OffsetTimeOriginal', 'OffsetTimeDigitized', 'OffsetTime')
    for index, (tag, offset) in enumerate(zip(times, offsets), 1):
        vals = get(tag, offset)
        state = 'missing' if vals[tag] is None else 'valid' if timestamp(record, tag, offset) else 'conflict'
        add(f'T{index:02}', 'Thời gian', vals, 'Ngày giờ EXIF và offset khai báo phải đọc được', state,
            'Thiếu mốc thời gian.' if state == 'missing' else
            'Mốc thời gian hoặc offset sai định dạng.' if state == 'conflict' else 'Mốc EXIF hợp lệ.',
            'cần kiểm tra' if state == 'conflict' else 'thông tin')
    capture = timestamp(record, times[0], offsets[0])
    modify = timestamp(record, times[2], offsets[2])
    comparable = capture and modify and capture.tzinfo is not None and modify.tzinfo is not None
    conflict = bool(comparable and modify < capture)
    add('T04', 'Thời gian', get(times[0], offsets[0], times[2], offsets[2]),
        'So sánh khi cả hai mốc có offset hợp lệ', 'conflict' if conflict else 'valid' if comparable else 'insufficient',
        'Giờ sửa khai báo trước giờ chụp.' if conflict else 'Đối chiếu giờ chụp và giờ sửa từ EXIF.',
        'cần kiểm tra' if conflict else 'thông tin')

    coords = get('GPSLatitude', 'GPSLongitude', 'GPSLatitudeRef', 'GPSLongitudeRef', group='GPS')
    lat, lon = coords['GPSLatitude'], coords['GPSLongitude']
    gps_state = 'missing' if lat is None and lon is None else 'insufficient' if lat is None or lon is None else \
        'valid' if gps_valid(record) == 1 else 'conflict'
    add('G01', 'GPS', coords, 'Cặp tọa độ, miền giá trị và chỉ báo bán cầu', gps_state,
        'Kiểm tra đầy đủ và hợp lệ của tọa độ nhúng.',
        'cần kiểm tra' if gps_state == 'conflict' else 'thông tin')
    altitude = get('GPSAltitude', 'GPSAltitudeRef', group='GPS')
    alt, ref = altitude.values()
    invalid = (alt is not None and (numeric(alt) is None or alt < 0)) or (ref is not None and ref not in (0, 1))
    add('G02', 'GPS', altitude, 'Độ lớn hữu hạn không âm, hướng độ cao EXIF 0 hoặc 1',
        'conflict' if invalid else 'valid' if alt is not None and ref is not None else 'missing',
        'Độ cao được diễn giải cùng chỉ báo hướng.', 'cần kiểm tra' if invalid else 'thông tin')
    gps_time = get('GPSDateStamp', 'GPSTimeStamp', group='GPS')
    day, time = gps_time.values()
    gps_parsed = None
    if day is not None and time is not None:
        from datetime import timezone
        for fmt in ('%Y:%m:%d %H:%M:%S.%f', '%Y:%m:%d %H:%M:%S'):
            try:
                gps_parsed = datetime.strptime(f'{day} {time}', fmt).replace(tzinfo=timezone.utc)
                break
            except ValueError:
                continue
    add('G03', 'GPS', gps_time, 'Ngày giờ GPS UTC có đủ hai trường và định dạng hợp lệ',
        'missing' if day is None or time is None else 'valid' if gps_parsed else 'conflict',
        'Ngày giờ GPS độc lập với đồng hồ chụp.', 'cần kiểm tra' if day and time and not gps_parsed else 'thông tin')
    compare_gps = gps_parsed is not None and capture is not None and capture.tzinfo is not None
    seconds = (gps_parsed - capture).total_seconds() if compare_gps else None
    add('G04', 'GPS', dict(gps_time, DateTimeOriginal=get('DateTimeOriginal')['DateTimeOriginal'],
                            OffsetTimeOriginal=get('OffsetTimeOriginal')['OffsetTimeOriginal']),
        'Tính chênh lệch chỉ khi có offset chụp', 'valid' if compare_gps else 'insufficient',
        f'Chênh lệch GPS trừ thời điểm chụp {seconds:g} giây. Có thể là lần định vị khác.' if compare_gps
        else 'Thiếu cơ sở đồng bộ UTC.')

    device = get('Make', 'Model', 'LensMake', 'LensModel')
    notes = any(key.startswith('MakerNotes:') for key in record)
    add('D01', 'Thiết bị', dict(device, MakerNotes=notes), 'Kiểm tra độ phủ thông tin nhận dạng',
        'valid' if device['Make'] and device['Model'] else 'missing',
        'Hãng, mẫu, ống kính và ghi chú của hãng phục vụ đối chiếu.')
    make, model = device['Make'], device['Model']
    alternate = {name: field(record, name, 'XMP') for name in ('Make', 'Model')}
    has_alternate = [(a, b) for a, b in ((make, alternate['Make']), (model, alternate['Model']))
                     if isinstance(a, str) and isinstance(b, str)]
    differs = any(a.strip().casefold() != b.strip().casefold() for a, b in has_alternate)
    add('D02', 'Thiết bị', dict(EXIF=device, XMP=alternate), 'So khớp khai báo EXIF và XMP',
        'conflict' if differs else 'valid' if has_alternate else 'insufficient',
        'Khác biệt giữa hai vùng metadata có thể xuất hiện sau chỉnh sửa hợp pháp.',
        'cần kiểm tra' if differs else 'thông tin')

    for index, tag in enumerate(('ISO', 'ExposureTime', 'FNumber', 'FocalLength', 'Flash', 'ExposureCompensation'), 1):
        value = get(tag)[tag]
        number = numeric(value)
        valid = number is not None and (tag == 'ExposureCompensation'
                                        or (number >= 0 if tag == 'Flash' else number > 0))
        # Một số camera dùng ISO 0 làm mã không khai báo.
        state = 'missing' if value is None or (tag == 'ISO' and value == 0) else 'valid' if valid else 'conflict'
        add(f'C{index:02}', 'Thông số chụp', {tag: value}, 'Kiểm tra kiểu và miền giá trị vật lý',
            state, 'Giá trị ngoài miền cần đối chiếu với quy cách thiết bị.' if state == 'conflict'
            else 'Khai báo thông số chụp.', 'cần kiểm tra' if state == 'conflict' else 'thông tin')
    software = get('Software', 'CreatorTool', 'ProcessingSoftware')
    history = {key: val for key, val in record.items() if key.startswith('XMP:') and 'History' in key.rsplit(':', 1)[-1]}
    add('S01', 'Phần mềm', dict(software, XMP=any(key.startswith('XMP:') for key in record), history=history),
        'Tham chiếu lịch sử xử lý nếu có', 'valid' if history or any(software.values()) else 'missing',
        'Khai báo phần mềm và lịch sử xử lý là thông tin bổ sung.')
    return results

