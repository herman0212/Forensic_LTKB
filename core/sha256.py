"""Đọc ảnh chỉ đọc và kiểm chứng byte giữa hai lần phân tích."""

import hashlib
import re
from pathlib import Path


def sha256_file(path: Path) -> str:
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def compare_sha256(before, after):
    return bool(before and after and re.fullmatch(r'[0-9a-f]{64}', before) and before == after)


def verify_integrity(before, after):
    if before is None or after is None:
        return 'UNVERIFIED'
    return 'PASS' if compare_sha256(before, after) else 'FAIL'

