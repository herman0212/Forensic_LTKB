"""Kiểm tra manifest, các SHA-256 và quan hệ nguồn–bản sao."""

import argparse
import json
import re
from collections import defaultdict
from pathlib import Path, PurePosixPath, PureWindowsPath

from core.integrity import sha256_file

ROOT = Path(__file__).resolve().parents[1]
REQUIRED = set('image_id parent_id relative_path source device_make device_model label scenario modified_tags original_sha256 current_sha256 split transformation_history'.split())
LABELS = {'original', 'manipulated', 'benign_processed'}
SPLITS = {'train', 'validation', 'test'}
SCENARIOS = {f'M{number:02}' for number in range(1, 7)}


def validate(entries, root=None, official=False):
    errors, by_id, by_path = [], {}, set()
    hashes, labels = defaultdict(list), defaultdict(set)
    if not isinstance(entries, list) or not entries:
        return ['Manifest thiếu danh sách bản ghi'], {}
    for index, row in enumerate(entries):
        if not isinstance(row, dict) or not REQUIRED <= row.keys():
            errors.append(f'Bản ghi {index} thiếu trường bắt buộc')
            continue
        identifier, relative, parent = (row[key] for key in ('image_id', 'relative_path', 'parent_id'))
        source, label, split = (row[key] for key in ('source', 'label', 'split'))
        if not isinstance(identifier, str) or not identifier or identifier in by_id:
            errors.append(f'Bản ghi {index} có image_id trùng hoặc sai kiểu')
            continue
        by_id[identifier] = row
        if (not isinstance(relative, str) or not relative or '\\' in relative or '\x00' in relative
                or PurePosixPath(relative).is_absolute() or PureWindowsPath(relative).drive
                or any(part in {'', '..', '.'} for part in relative.split('/')) or relative.casefold() in by_path):
            errors.append(f'{identifier} có đường dẫn không an toàn hoặc bị trùng')
        else:
            by_path.add(relative.casefold())
            if root is not None:
                try:
                    path = (root / relative).resolve()
                    if not path.is_relative_to(root.resolve()) or sha256_file(path) != row['current_sha256']:
                        errors.append(f'{identifier} sai vị trí hoặc SHA-256')
                except (OSError, ValueError) as error:
                    errors.append(f'{identifier} không đọc được tệp: {error}')
        if not isinstance(source, str) or not source or any(
                row[key] is not None and not isinstance(row[key], str) for key in ('device_make', 'device_model')):
            errors.append(f'{identifier} sai kiểu nguồn hoặc thông tin thiết bị')
        if not isinstance(label, str) or label not in LABELS or (
                split is not None and (not isinstance(split, str) or split not in SPLITS)):
            errors.append(f'{identifier} có nhãn hoặc phân vùng không hợp lệ')
            continue
        if not isinstance(row['modified_tags'], list) or not isinstance(row['transformation_history'], list):
            errors.append(f'{identifier} có lịch sử hoặc danh sách tag không hợp lệ')
        if label == 'original' and (parent is not None or row['original_sha256'] != row['current_sha256']
                                    or row['scenario'] is not None or row['modified_tags'] or row['transformation_history']):
            errors.append(f'{identifier} không phù hợp với nhãn original')
        if label == 'manipulated' and (row['scenario'] not in tuple(SCENARIOS) or not row['modified_tags']
                                       or row['original_sha256'] == row['current_sha256']):
            errors.append(f'{identifier} thiếu dấu vết can thiệp đã xác minh')
        if label != 'original' and (not isinstance(parent, str) or not parent or not row['transformation_history']):
            errors.append(f'{identifier} thiếu ảnh nguồn hoặc lịch sử xử lý')
        if (official and split is None) or (split == 'train' and label != 'original'):
            errors.append(f'{identifier} sai điều kiện phân vùng')
        labels[split].add(label)
        for key in ('original_sha256', 'current_sha256'):
            value = row[key]
            if not isinstance(value, str) or not re.fullmatch(r'[0-9a-f]{64}', value):
                errors.append(f'{identifier} sai định dạng {key}')
        current = row['current_sha256']
        if isinstance(current, str):
            hashes[current].append((identifier, split))

    for identifier, row in by_id.items():
        parent = row['parent_id']
        if parent is None:
            continue
        source = by_id.get(parent) if isinstance(parent, str) else None
        if not source or source['label'] != 'original' or source['parent_id'] is not None:
            errors.append(f'{identifier} tham chiếu ảnh nguồn không hợp lệ')
        elif source['split'] != row['split'] or source['current_sha256'] != row['original_sha256']:
            errors.append(f'{identifier} rò rỉ parent_id hoặc sai SHA-256 nguồn')

    duplicates = {}
    for digest, references in hashes.items():
        if len(references) > 1:
            duplicates[digest] = [identifier for identifier, _ in references]
        if len({split for _, split in references}) > 1:
            errors.append(f'Trùng SHA-256 giữa các phân vùng: {digest}')
    if official:
        if labels['train'] != {'original'}:
            errors.append('Train cần có ảnh tham chiếu')
        for split in ('validation', 'test'):
            if labels[split] != LABELS:
                errors.append(f'{split} thiếu một hoặc nhiều nhãn')
    return errors, duplicates


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('manifest', type=Path)
    parser.add_argument('--official', action='store_true', help='Kiểm tra điều kiện phân vùng chính thức')
    args = parser.parse_args()
    manifest = json.loads(args.manifest.read_text(encoding='utf-8'))
    errors, duplicates = validate(manifest, ROOT, args.official)
    print(json.dumps(dict(errors=errors, duplicates=duplicates), ensure_ascii=False, indent=2))
    return int(bool(errors))


if __name__ == '__main__':
    raise SystemExit(main())
