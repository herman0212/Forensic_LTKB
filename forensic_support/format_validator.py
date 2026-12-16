"""Kiểm tra chữ ký và cấu trúc bao của JPEG."""

from pathlib import Path

SOF_MARKERS = {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}


def validate_jpeg(path: Path) -> None:
    """Báo ValueError nếu thiếu header, khung, phần quét hoặc dấu kết thúc."""
    with path.open('rb') as stream:
        if stream.read(2) != b'\xff\xd8':
            raise ValueError('Thiếu chữ ký SOI của JPEG')
        size = stream.seek(0, 2)
        stream.seek(2)
        has_frame = False
        while stream.tell() < size:
            if stream.read(1) != b'\xff':
                break
            marker = stream.read(1)
            while marker == b'\xff':
                marker = stream.read(1)
            if not marker or marker[0] in {0, 0xD8, 0xD9, *range(0xD0, 0xD8)}:
                break
            if marker == b'\x01':  # TEM không có độ dài đoạn.
                continue
            length = int.from_bytes(stream.read(2), 'big')
            end = stream.tell() + length - 2
            if length < 2 or end >= size:
                break
            if marker[0] in SOF_MARKERS:
                frame = stream.read(6) if length >= 8 else b''
                has_frame = (len(frame) == 6 and frame[5] > 0 and length == 8 + 3 * frame[5]
                             and int.from_bytes(frame[3:5], 'big') > 0)
                if not has_frame:
                    break
            if marker == b'\xda':
                components = stream.read(1) if length >= 6 else b''
                if has_frame and components and components[0] > 0 and length == 6 + 2 * components[0]:
                    # Chỉ tìm dấu EOI, không giải mã phần quét hay đọc pixel.
                    stream.seek(end)
                    previous = b''
                    for block in iter(lambda: stream.read(128 * 1024), b''):
                        if b'\xff\xd9' in previous + block:
                            return
                        previous = block[-1:]
                break
            stream.seek(end)
    raise ValueError('Cấu trúc JPEG thiếu hoặc không hợp lệ')
