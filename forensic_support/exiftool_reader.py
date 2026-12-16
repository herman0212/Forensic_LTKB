"""Đọc theo lô bằng ExifTool, giữ nhóm gốc, vị trí và số bản sao tag."""

import json
import os
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class ExifToolError(RuntimeError):
    pass


def executable_path(explicit=None):
    if explicit:
        candidate = str(Path(explicit).expanduser().resolve())
    else:
        bundled = ROOT / 'tools/exiftool/exiftool.exe'
        candidate = str(bundled) if bundled.is_file() else shutil.which('exiftool')
    if not candidate or not Path(candidate).is_file():
        raise ExifToolError('Chưa tìm thấy chương trình ExifTool')
    return candidate


def run_tool(executable, args, timeout, argument_file=None):
    try:
        return subprocess.run([executable, '-config', '', *args], input=argument_file,
                              capture_output=True, timeout=timeout, check=False)
    except subprocess.TimeoutExpired as error:
        raise ExifToolError(f'ExifTool quá hạn {timeout} giây') from error
    except OSError as error:
        raise ExifToolError(f'Không thể chạy ExifTool: {error}') from error


def version(executable):
    result = run_tool(executable, ['-ver'], 15)
    value = result.stdout.decode('utf-8', errors='replace').strip()
    if result.returncode or not value:
        raise ExifToolError('Không đọc được phiên bản ExifTool')
    return value


def distinct_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f'Khóa JSON trùng: {key}')
        result[key] = value
    return result


def read_batch(paths, executable, timeout=60):
    """Trả về bản ghi theo Path tuyệt đối. Lỗi cấp tệp nằm trong bản ghi."""
    if not paths:
        return {}
    absolute = [Path(path).resolve() for path in paths]
    names = [path.as_posix() for path in absolute]
    if any('\n' in name or '\r' in name for name in names):
        raise ExifToolError('Đường dẫn chứa ký tự xuống dòng')
    result = run_tool(executable, ['-charset', 'filename=UTF8', '-j', '-G0:1:4', '-a', '-s', '-n', '-@', '-'],
                      timeout, ('\n'.join(names) + '\n').encode('utf-8'))
    try:
        records = json.loads(result.stdout, object_pairs_hook=distinct_keys)
        if not isinstance(records, list):
            raise ValueError('JSON không phải danh sách')
        indexed = {}
        for record in records:
            name = os.path.normcase(os.path.normpath(record['SourceFile']))
            if name in indexed:
                raise ValueError('ExifTool trả về nhiều bản ghi cho cùng đường dẫn')
            indexed[name] = record
        file_error = len(indexed) < len(absolute) or any(
            any(key.split(':')[-1] == 'Error' for key in row) for row in records)
        if result.returncode not in (0, 1) or (result.returncode == 1 and not file_error):
            raise ValueError(f'ExifTool thoát với mã {result.returncode}')
    except (ValueError, KeyError, TypeError) as error:
        detail = result.stderr.decode('utf-8', errors='replace').strip()
        raise ExifToolError(f'Kết quả ExifTool không hợp lệ: {error}. {detail}') from error
    return {path: indexed.get(os.path.normcase(os.path.normpath(path))) for path in absolute}
