"""Các quy ước đếm trường và đo độ khả dụng trên ảnh đọc thành công."""

import json
import math
import re
from collections import Counter
from datetime import datetime, timezone
from statistics import median

FIELD_GROUPS = {
    'File': 'FileSize ImageWidth ImageHeight',
    'EXIF': ('Orientation ColorSpace Make Model LensMake LensModel FocalLength FocalLengthIn35mmFormat '
             'ISO ExposureTime FNumber ExposureCompensation Flash WhiteBalance MeteringMode ExposureProgram '
             'DateTimeOriginal CreateDate ModifyDate OffsetTimeOriginal OffsetTimeDigitized OffsetTime '
             'SubSecTimeOriginal Software ProcessingSoftware'),
    'GPS': 'GPSLatitude GPSLongitude GPSAltitude GPSDateStamp GPSTimeStamp GPSImgDirection GPSHPositioningError',
    'XMP': 'CreatorTool History HistoryAction HistoryWhen HistorySoftwareAgent HistoryParameters',
}
FIELDS = {name: group for group, names in FIELD_GROUPS.items() for name in names.split()}
GROUPS = ('File', 'EXIF', 'GPS', 'XMP', 'IPTC', 'MakerNotes', 'Composite')
CODE_FIELDS = {'Orientation', 'ColorSpace', 'Flash', 'WhiteBalance', 'MeteringMode', 'ExposureProgram'}


def group_of(key):
    parts = key.split(':')
    family = parts[0]
    if family == 'EXIF' and 'GPS' in parts[1:-1]:
        return 'GPS'
    return family


def present(value):
    return value is not None and value != '' and value != [] and value != {}


def field(record, tag, group=None):
    preferred = group or FIELDS[tag]
    matches = [(key, value) for key, value in record.items()
               if key.rsplit(':', 1)[-1] == tag and group_of(key) == preferred and present(value)]
    if preferred == 'EXIF':
        matches.sort(key=lambda pair: ('IFD1' in pair[0].split(':'), 'ExifIFD' not in pair[0].split(':'), pair[0]))
        matches = [pair for pair in matches if 'IFD1' not in pair[0].split(':')]
    return matches[0][1] if matches else None


def names_by_group(record):
    return Counter(group_of(key) for key, value in record.items() if ':' in key and present(value))


def embedded_count(groups):
    return sum(count for group, count in groups.items() if group not in {'File', 'System', 'ExifTool', 'Composite'})


def missing_ratio(record):
    return sum(field(record, name) is None for name in FIELDS) / len(FIELDS)


def numeric(value):
    if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
        return value
    return None


def summarize(values, range_allowed=True):
    found = [value for value in values if present(value)]
    numbers = [numeric(value) for value in found]
    types = Counter(type(value).__name__ for value in found)
    return dict(present=len(found), missing=len(values)-len(found),
                rate=len(found)/len(values) if values else None, types=dict(types),
                distinct=len({json.dumps(value, sort_keys=True, ensure_ascii=False) for value in found}),
                min=min(numbers) if found and range_allowed and None not in numbers else None,
                max=max(numbers) if found and range_allowed and None not in numbers else None,
                median=median(numbers) if found and range_allowed and None not in numbers else None)


def gps_valid(record):
    lat = numeric(field(record, 'GPSLatitude'))
    lon = numeric(field(record, 'GPSLongitude'))
    if lat is None or lon is None:
        return None
    lat_ref = field(record, 'GPSLatitudeRef', 'GPS')
    lon_ref = field(record, 'GPSLongitudeRef', 'GPS')
    return int(abs(lat) <= 90 and abs(lon) <= 180 and lat_ref in {'N', 'S'} and lon_ref in {'E', 'W'})


def timestamp(record, tag, offset_tag):
    value = field(record, tag)
    if not isinstance(value, str):
        return None
    offset = field(record, offset_tag)
    try:
        date = datetime.strptime(value, '%Y:%m:%d %H:%M:%S')
        if offset is None:
            return date
        if not isinstance(offset, str) or not re.fullmatch(r'[+-](?:0\d|1[0-4]):[0-5]\d', offset):
            return None
        if offset[1:3] == '14' and offset[-2:] != '00':
            return None
        return datetime.fromisoformat(date.isoformat() + offset)
    except ValueError:
        return None


def capture_diff(record, tag, offset_tag):
    capture = timestamp(record, 'DateTimeOriginal', 'OffsetTimeOriginal')
    other = timestamp(record, tag, offset_tag)
    if capture is None or other is None or (capture.tzinfo is None) != (other.tzinfo is None):
        return None
    return (other - capture).total_seconds()


def gps_capture_diff(record):
    capture = timestamp(record, 'DateTimeOriginal', 'OffsetTimeOriginal')
    day = field(record, 'GPSDateStamp')
    time = field(record, 'GPSTimeStamp')
    if capture is None or capture.tzinfo is None or not isinstance(day, str) or not isinstance(time, str):
        return None
    try:
        gps = datetime.strptime(f'{day} {time}', '%Y:%m:%d %H:%M:%S.%f' if '.' in time else '%Y:%m:%d %H:%M:%S')
        return (gps.replace(tzinfo=timezone.utc) - capture).total_seconds()
    except ValueError:
        return None


def dimension_feature(record, name):
    width = numeric(field(record, 'ImageWidth'))
    height = numeric(field(record, 'ImageHeight'))
    if not width or not height or width < 0 or height < 0:
        return None
    if name == 'aspect_ratio':
        return width / height
    if name == 'megapixels':
        return width * height / 1_000_000
    size = numeric(field(record, 'FileSize'))
    return size / (width * height) if size is not None and size > 0 else None


def exposure_value(record):
    aperture = numeric(field(record, 'FNumber'))
    exposure = numeric(field(record, 'ExposureTime'))
    return math.log2(aperture**2 / exposure) if aperture and aperture > 0 and exposure and exposure > 0 else None
