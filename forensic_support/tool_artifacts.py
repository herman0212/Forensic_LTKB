"""Kiểm toán đầy đủ chênh lệch metadata và tạo bản ghi lại có đối chứng."""

import shutil
from collections import Counter
from tempfile import TemporaryDirectory

from core.dataset_variants import SYSTEM, check_file, write_tags
from core.integrity import sha256_file
from core.metadata_layout import is_layout_tag
from core.metadata_survey import group_of
from core.stage_b_quality import safe_file

CONTROL_FIELDS = ('EXIF:IFD0:Software', 'EXIF:IFD0:Model', 'EXIF:ExifIFD:DateTimeOriginal')
DESCRIPTION = 'EXIF:IFD0:ImageDescription'
VOLATILE = {'SourceFile', 'FileName', 'Directory', 'FileAccessDate', 'FileModifyDate',
            'FileCreateDate', 'FilePermissions', 'ExifToolVersion', 'Warning', 'Error'}


def deltas(before, after):
    return {key: dict(before=before.get(key), after=after.get(key), before_present=key in before,
                      after_present=key in after)
            for key in sorted(before.keys() | after.keys())
            if (key in before) != (key in after) or before.get(key) != after.get(key)}


def was_requested(key, change, requested, gps_alias=False):
    tag = key.rsplit(':', 1)[-1].casefold()
    group = group_of(key).casefold()
    for spec, value in requested:
        family, _, name = spec.casefold().rpartition(':')
        groups = {'exif', 'gps', 'makernotes'} if family == 'exif' else {family}
        if name == 'all':
            if not change['after_present'] and group_of(key) not in SYSTEM and (not family or group in groups):
                return True
        elif tag == name and group == family:
            # Khóa trùng ở một IFD/bản sao khác không mặc nhiên là thay đổi đã yêu cầu.
            parts = key.split(':')[1:-1]
            if 'IFD1' in parts or (not gps_alias and any(part.startswith('Copy') for part in parts)):
                continue
            if value == '' and not change['after_present']:
                return True
            if value != '' and change['after_present']:
                try:
                    left, slash, right = str(value).partition('/')
                    target = float(left) / (float(right) if slash else 1)
                    actual = float(change['after'])
                    equal = abs(target - actual) < max(abs(target) * 1e-4, 1e-6)
                except (TypeError, ValueError, ZeroDivisionError):
                    equal = str(value) == str(change['after'])
                if equal:
                    return True
    return False


def classify_deltas(before, after, requested=()):
    categories = {}
    for key, change in deltas(before, after).items():
        tag = key.rsplit(':', 1)[-1]
        group = group_of(key)
        if tag in VOLATILE or group in {'System', 'ExifTool'}:
            category = 'observation_context'
        elif group == 'Composite':
            category = 'composite'
        elif group == 'File':
            category = 'file_structure'
        elif was_requested(key, change, requested):
            category = 'intended'
        elif (group == 'GPS' and 'Copy' in key and f'EXIF:GPS:{tag}' not in after
              and was_requested(key, change, requested, gps_alias=True)):
            category = 'intended_raw_representation'
        elif is_layout_tag(key):
            category = 'internal_layout'
        else:
            category = 'unrequested_embedded'
        categories[key] = dict(change, category=category)
    return categories


def artifact_matrix(entries, metadata, controls):
    originals = {row['image_id']: row for row in entries if row['label'] == 'original'}
    counts = {}
    anomalies = []
    evidence = []
    for row in entries:
        if row['label'] != 'manipulated':
            continue
        if row['parent_id'] not in originals or any(image not in metadata for image in (row['image_id'], row['parent_id'])):
            anomalies.append(row['image_id'])
            continue
        changes = classify_deltas(metadata[row['parent_id']], metadata[row['image_id']],
                                  row['transformation_history'][0]['requested'])
        evidence.append(dict(image_id=row['image_id'], parent_id=row['parent_id'], split=row['split'],
                             scenario=row['scenario'], difficulty=row['difficulty'], changes=changes))
        for key, item in changes.items():
            counts.setdefault((row['split'], item['category']), Counter()).update([key])
    control_counts = Counter(key for row in controls if row['status'] == 'verified_rewrite'
                             for key, item in row['changes'].items()
                             if item['category'] in {'internal_layout', 'unrequested_embedded'})
    return dict(evidence=evidence, anomalies=anomalies,
                counts={f'{split}/{category}': dict(counter.most_common())
                        for (split, category), counter in sorted(counts.items())},
                rewrite_control_tags=dict(control_counts.most_common()))


def control_report(parent, executable, root, previous=None, output_root=None):
    source = safe_file(root, parent['relative_path'])
    expected = parent['current_sha256']
    original, _ = check_file(source, executable, expected)
    identity = f"{parent['image_id']}__rewrite_control"
    output_dir = (output_root or root / 'dataset/rewrite_control') / parent['split']
    output_dir.mkdir(parents=True, exist_ok=True)
    output = safe_file(root, (output_dir / (identity + '.jpg')).relative_to(root).as_posix())
    proof = dict(image_id=identity, parent_id=parent['image_id'], split=parent['split'],
                 role='quality_control_only', source_sha256=expected)
    if output.exists():
        if not previous or previous['source_sha256'] != expected:
            raise ValueError('Bản đối chứng đã tồn tại nhưng thiếu biên nhận khớp nguồn')
        after, verified = check_file(output, executable, previous['sha256'])
        if verified['after_sha256'] != previous['sha256']:
            raise ValueError('SHA-256 đối chứng không còn khớp biên nhận')
        return dict(previous, changes=classify_deltas(original, after))
    with TemporaryDirectory(dir=output_dir) as directory:
        temporary = type(output)(directory) / output.name
        shutil.copyfile(source, temporary)
        if sha256_file(temporary) != expected:
            raise ValueError('Bản sao trước khi ghi khác byte với nguồn')
        safe = next(((key, val) for key in CONTROL_FIELDS if isinstance(val := original.get(key), str)
                     and val and '\n' not in val and '\r' not in val), None)
        if not safe:
            raise ValueError('Không có tag EXIF hiện hữu phù hợp để tái ghi')
        key, value = safe
        warnings = [write_tags(executable, temporary, [f'-{key}={value}'])]
        method = 'write_existing_value'
        if sha256_file(temporary) == expected:
            original_text = original.get(DESCRIPTION, '')
            if not isinstance(original_text, str) or any(char in original_text for char in '\r\n'):
                raise ValueError('Không thể ghi rồi phục hồi ImageDescription an toàn')
            method = 'write_and_restore_description'
            marker = 'Forensic_LTKB temporary rewrite verification'
            if original_text == marker:
                marker += ' control'
            warnings.append(write_tags(executable, temporary, [f'-{DESCRIPTION}={marker}']))
            warnings.append(write_tags(executable, temporary, [f'-{DESCRIPTION}={original_text}']))
        after, verified = check_file(temporary, executable)
        digest = verified['after_sha256']
        if sha256_file(source) != expected:
            raise ValueError('SHA-256 nguồn thay đổi trong lúc chạy kiểm soát')
        changes = classify_deltas(original, after)
        substantive = [name for name, item in changes.items() if item['category'] == 'unrequested_embedded']
        status = ('review_semantic_change' if substantive else 'no_byte_change' if digest == expected
                  else 'verified_rewrite')
        proof.update(method=method, rewritten_tag=key, original_value=value, final_value=after.get(key),
                     source_sha256_after=expected, sha256=digest, changes=changes, warnings=warnings, status=status,
                     unexpected_embedded=substantive)
        if status == 'verified_rewrite':
            temporary.rename(output)
            proof['relative_path'] = output.relative_to(root).as_posix()
    return proof

