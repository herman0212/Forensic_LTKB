"""Tạo và xác minh các bản đối chứng trên bản sao của ảnh đã chia tập."""

import random
import shutil
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from core.exiftool_reader import ExifToolError, run_tool
from core.integrity import sha256_file
from core.metadata_survey import field, group_of
from scripts.collect_vision import ROOT, SEED
from scripts.survey_metadata import analyze_batch

DIFFICULTIES = ('easy', 'medium', 'hard')
SCENARIOS = tuple(f'M{number:02}' for number in range(1, 7))
DERIVED = ROOT / 'dataset/derived'
SYSTEM = {'File', 'System', 'ExifTool', 'Composite'}


def embedded(metadata):
    return {key: value for key, value in metadata.items() if ':' in key and group_of(key) not in SYSTEM}


def metadata_delta(before, after):
    before = embedded(before)
    after = embedded(after)
    return {key: dict(before=before.get(key), after=after.get(key)) for key in sorted(before.keys() | after.keys())
            if (key in before) != (key in after) or before.get(key) != after.get(key)}


def simple_diff(delta):
    return {key.rsplit(':', 1)[-1] for key in delta}


def date_values(before, difficulty, rng):
    try:
        baseline = datetime.strptime(str(field(before, 'DateTimeOriginal')), '%Y:%m:%d %H:%M:%S')
    except ValueError:
        baseline = datetime(2016, rng.randint(1, 12), rng.randint(1, 25), rng.randint(8, 16))
    if difficulty == 'easy':
        shifted = baseline + timedelta(days=rng.randint(540, 2000))
    elif difficulty == 'medium':
        shifted = baseline + timedelta(hours=rng.randint(2, 31), minutes=rng.randint(1, 59))
    else:
        shifted = baseline + timedelta(seconds=rng.randint(2, 320))
    value = shifted.strftime('%Y:%m:%d %H:%M:%S')
    names = ['DateTimeOriginal', 'CreateDate', 'ModifyDate'] if difficulty == 'hard' else ['DateTimeOriginal']
    return [(f'EXIF:{name}', value) for name in names]


def gps_values(before, difficulty, rng):
    choices = [(45.1, 8.4), (36.5, -4.2), (-34.9, -56.1), (35.4, 136.7), (18.1, 102.6)]
    original_lat, original_lon = field(before, 'GPSLatitude'), field(before, 'GPSLongitude')
    lat_ref, lon_ref = field(before, 'GPSLatitudeRef', 'GPS'), field(before, 'GPSLongitudeRef', 'GPS')
    if (difficulty != 'easy' and isinstance(original_lat, (int, float)) and isinstance(original_lon, (int, float))
            and abs(original_lat) <= 89 and abs(original_lon) <= 179 and lat_ref in ('N', 'S') and lon_ref in ('E', 'W')):
        scale = .005 if difficulty == 'hard' else .15
        lat = original_lat * (-1 if lat_ref == 'S' else 1) + rng.uniform(.001, scale)
        lon = original_lon * (-1 if lon_ref == 'W' else 1) - rng.uniform(.001, scale)
    else:
        lat, lon = rng.choice(choices)
        lat += rng.uniform(.01, .2)
        lon += rng.uniform(.01, .2)
    values = [('GPSLatitude', f'{abs(lat):.7f}'), ('GPSLatitudeRef', 'S' if lat < 0 else 'N'),
              ('GPSLongitude', f'{abs(lon):.7f}'), ('GPSLongitudeRef', 'W' if lon < 0 else 'E')]
    if difficulty == 'easy':
        values += [('GPSAltitude', str(rng.randint(2200, 8000))), ('GPSAltitudeRef', '0')]
    return [(f'GPS:{tag}', value) for tag, value in values]


def camera_values(before, difficulty, rng):
    models = [('Apple', 'iPhone 7'), ('samsung', 'SM-G930F'), ('SONY', 'F5121'), ('HUAWEI', 'VTR-L29'),
              ('motorola', 'Moto G (5)')]
    current = (field(before, 'Make'), field(before, 'Model'))
    make, model = rng.choice([item for item in models if item != current])
    if difficulty == 'easy':
        return [('EXIF:Model', model), ('EXIF:LensModel', rng.choice(['EF 85mm f/1.8 USM', 'AF-S DX 35mm f/1.8G']))]
    if difficulty == 'medium':
        return [('EXIF:Model', model)]
    return [('EXIF:Make', make), ('EXIF:Model', model)]


def exposure_values(before, difficulty, rng):
    if difficulty == 'easy':
        return [('EXIF:ISO', str(rng.choice([6400, 12800, 25600]))),
                ('EXIF:FNumber', str(rng.choice([11, 16, 22])))]
    if difficulty == 'medium':
        return [('EXIF:ExposureTime', f'1/{rng.randint(15, 80)}'),
                ('EXIF:ExposureCompensation', rng.choice(['-2/3', '1/3', '2/3']))]
    old = field(before, 'ISO')
    return [('EXIF:ISO', str(rng.choice([item for item in [80, 100, 125, 160, 200, 250, 320, 400] if item != old])))]


def removal_values(before, difficulty, rng):
    if not embedded(before):
        raise ValueError('Nguồn chưa có tag nhúng để xóa')
    if difficulty == 'easy':
        return [('all', '')]
    candidates = ['EXIF:Software', 'EXIF:LensModel', 'EXIF:GPSHPositioningError',
                  'EXIF:SubSecTimeOriginal', 'EXIF:ExposureCompensation', 'EXIF:WhiteBalance']
    available = [candidate for candidate in candidates if any(
        key.startswith('EXIF:') and key.endswith(':' + candidate.split(':')[-1]) for key in before)]
    if not available:
        if difficulty == 'hard':
            raise ValueError('Thiếu tag tùy chọn cho biến thể xóa khó')
        return [('EXIF:all', '')]
    return [(key, '') for key in rng.sample(available, min(3 if difficulty == 'medium' else 1, len(available)))]


def modifications(scenario, difficulty, before, rng):
    handlers = {'M01': date_values, 'M02': gps_values, 'M03': camera_values,
                'M04': exposure_values, 'M05': removal_values}
    if scenario == 'M06':
        return date_values(before, difficulty, rng) + gps_values(before, difficulty, rng) + exposure_values(before, difficulty, rng)
    return handlers[scenario](before, difficulty, rng)


def expected_change(assignments, before, after, delta):
    changed = simple_diff(delta)
    meaningful = []
    for key, target in assignments:
        if key == 'all':
            return bool(embedded(before)) and not any(group_of(tag) in {'EXIF', 'GPS', 'IPTC', 'XMP', 'MakerNotes', 'ICC_Profile'}
                                                      for tag in embedded(after)) and bool(delta)
        if key.endswith(':all'):
            family = key.split(':')[0]
            groups = {family, 'GPS', 'MakerNotes'} if family == 'EXIF' else {family}
            if not any(group_of(tag) in groups for tag in embedded(before)):
                return False
            if any(group_of(tag) in groups for tag in embedded(after)):
                return False
            meaningful.append(True)
            continue
        family, tag = key.split(':')
        current = field(after, tag, family)
        if target == '':
            if current is not None:
                return False
        elif current is None:
            return False
        else:
            try:
                numerator, separator, denominator = target.partition('/')
                expected = float(numerator) / (float(denominator) if separator else 1)
                if abs(float(current) - expected) > max(1e-6, abs(expected) * 1e-4):
                    return False
            except (TypeError, ValueError, ZeroDivisionError):
                if str(current) != target:
                    return False
        meaningful.append(tag in changed)
    changed_families = {('GPS' if tag[1].startswith('GPS') else
                         'time' if tag[1] in ('DateTimeOriginal', 'CreateDate', 'ModifyDate') else 'other')
                        for key, _ in assignments if len(tag := key.split(':')) == 2 and tag[1] in changed}
    expected_groups = {('GPS' if key.startswith('GPS:') else
                        'time' if key.split(':')[-1] in ('DateTimeOriginal', 'CreateDate', 'ModifyDate') else 'other')
                       for key, _ in assignments}
    return bool(delta) and any(meaningful) and (len(expected_groups) < 3 or len(changed_families) == 3)


def write_tags(executable, path, args):
    lines = [*args, path.as_posix()]
    if any('\n' in line or '\r' in line for line in lines):
        raise ValueError('Tham số ExifTool chứa dòng mới')
    result = run_tool(executable, ['-charset', 'filename=UTF8', '-overwrite_original', '-@', '-'], 60,
                      ('\n'.join(lines) + '\n').encode('utf-8'))
    if result.returncode:
        raise ExifToolError(result.stderr.decode('utf-8', errors='replace').strip() or 'ExifTool ghi thất bại')
    return result.stderr.decode('utf-8', errors='replace').strip()


def check_file(path, executable, digest=None):
    expected = {path: digest} if digest else None
    check = analyze_batch([path], executable, 60, expected)[path]
    row = check.pop('metadata', None)
    if row is None:
        raise ValueError(f'Kiểm tra metadata thất bại cho {path.name}: {check}')
    return row, check


def build_variant(parent, before, executable, kind, difficulty=None, social=None, derived_root=None):
    source = ROOT / parent['relative_path']
    baseline = parent['current_sha256']
    if sha256_file(source) != baseline:
        raise ValueError('SHA-256 nguồn thay đổi trước khi tạo bản sao')
    scenario = kind if kind in SCENARIOS else None
    identity = f"{parent['image_id']}__{kind}" + (f'_{difficulty}' if difficulty else '')
    output = (derived_root or DERIVED) / parent['split'] / ('manipulated' if scenario else 'benign_processed') / (identity + '.jpg')
    output.parent.mkdir(parents=True, exist_ok=True)
    rng = random.Random(f'{SEED}:{identity}')
    actions, notes = [], ''
    with TemporaryDirectory(dir=output.parent) as directory:
        copy = Path(directory) / output.name
        if scenario:
            shutil.copyfile(source, copy)
            if sha256_file(copy) != baseline:
                raise ValueError('Bản sao trước can thiệp khác nguồn')
            actions = modifications(scenario, difficulty, before, rng)
            notes = write_tags(executable, copy, [f'-{key}={value}' for key, value in actions])
            tool = 'ExifTool'
        elif kind == 'privacy_gps':
            if not any(group_of(key) == 'GPS' for key in embedded(before)):
                raise ValueError('Nguồn không có GPS để xóa bảo vệ riêng tư')
            shutil.copyfile(source, copy)
            actions = [('GPS:all', '')]
            notes = write_tags(executable, copy, ['-GPS:all='])
            tool = 'ExifTool'
        elif kind == 'social':
            if social is None or not social.get('origin_verification', {}).get('verified') or social['parent_id'] != parent['image_id']:
                raise ValueError('Không có bản mạng xã hội đối chiếu theo mã VISION')
            shutil.copyfile(ROOT / social['relative_path'], copy)
            if sha256_file(copy) != social['sha256']:
                raise ValueError('SHA-256 bản VISION social khác nhật ký')
            tool = social['variant']
        else:
            # Pillow chỉ được dùng tạo ảnh đối chứng, mọi tag đều đọc qua ExifTool.
            from PIL import Image, ImageEnhance
            with Image.open(source) as image:
                if kind == 'resize':
                    scale = rng.choice([.5, .65, .8])
                    rendered = image.resize(tuple(max(1, round(d * scale)) for d in image.size), Image.Resampling.LANCZOS)
                    actions = [('scale', scale)]
                elif kind == 'editor_export':
                    factor = rng.choice([.85, .93, 1.06, 1.12])
                    rendered = ImageEnhance.Contrast(image).enhance(factor)
                    actions = [('contrast', factor)]
                else:
                    raise ValueError(f'Không hỗ trợ thao tác {kind}')
                quality = rng.choice([82, 88, 94])
                rendered.convert('RGB').save(copy, 'JPEG', quality=quality)
                actions.append(('quality', quality))
            tool = 'Pillow JPEG export'
        # Tệp đã ghi được xác minh bằng cùng bộ đọc chỉ đọc của Mốc A.
        after, check = check_file(copy, executable)
        delta = metadata_delta(before, after)
        if scenario and not expected_change(actions, before, after, delta):
            raise ValueError(f'{scenario} không xác minh được theo giá trị yêu cầu')
        if kind == 'privacy_gps' and any(group_of(key) == 'GPS' for key in embedded(after)):
            raise ValueError('Còn tag GPS sau xóa')
        digest = check['after_sha256']
        if digest == baseline:
            raise ValueError('Bản dẫn xuất có byte trùng với ảnh nguồn')
        if sha256_file(source) != baseline:
            raise ValueError('SHA-256 nguồn thay đổi trong khi tạo dẫn xuất')
        if output.exists():
            if sha256_file(output) != digest:
                raise ValueError(f'Tệp {output.name} sẵn có với nội dung khác')
        else:
            copy.rename(output)
    history = dict(action=kind, tool=tool, requested=actions, warnings=notes,
                   source_sha256_before=baseline, source_sha256_after=baseline,
                   derived_sha256_after_creation=digest, sha256_before_read=check['before_sha256'],
                   sha256_after_read=check['after_sha256'], verified=True)
    if social:
        history['matched_vision_variant'] = social['url']
        history['origin_verification'] = social['origin_verification']
    return dict(image_id=identity, parent_id=parent['image_id'], relative_path=output.relative_to(ROOT).as_posix(),
                source=parent['source'], source_url=social['url'] if social else parent['source_url'],
                license=parent.get('license'), device_id=parent['device_id'], device_make=parent['device_make'],
                device_model=parent['device_model'], label='manipulated' if scenario else 'benign_processed',
                scenario=scenario, difficulty=difficulty, modified_tags=sorted(delta),
                original_sha256=baseline, current_sha256=digest, split=parent['split'],
                transformation_history=[history]), delta

