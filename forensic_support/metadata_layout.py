"""Con trỏ vật lý và độ dài vùng dữ liệu, không dùng làm đặc trưng."""

LAYOUT_TAGS = frozenset(name.casefold() for name in (
    'ThumbnailOffset', 'ThumbnailLength', 'ThumbnailImageStart', 'ThumbnailImageLength',
    'PreviewImageStart', 'PreviewImageLength', 'PreviewImageOffset',
    'OtherImageStart', 'OtherImageLength', 'OtherImageOffset',
    'JPEGInterchangeFormat', 'JPEGInterchangeFormatLength', 'JpgFromRawStart', 'JpgFromRawLength',
    'StripOffsets', 'StripByteCounts', 'TileOffsets', 'TileByteCounts',
    'SubIFDOffset', 'SubIFDOffsets', 'ExifOffset', 'GPSInfo', 'InteropOffset',
    'MakerNoteOffset', 'MakerNoteByteOrder', 'MPImageStart', 'MPImageLength',
    'OffsetSchema', 'FaceInfoOffset', 'ImageDataOffset', 'ImageDataSize', 'ThumbnailTIFF', 'Padding',
))


def is_layout_tag(key):
    return key.rsplit(':', 1)[-1].casefold() in LAYOUT_TAGS


def without_layout(record):
    return {key: value for key, value in record.items() if not is_layout_tag(key)}

