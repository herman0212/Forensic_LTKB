"""Từ điển ứng viên và phép đo độ khả dụng, không khớp mô hình."""

from dataclasses import dataclass
from functools import partial
from typing import Callable

from .metadata_layout import without_layout
from .metadata_survey import (FIELDS, capture_diff, dimension_feature, embedded_count, exposure_value,
                              field, gps_capture_diff, gps_valid, missing_ratio, names_by_group, numeric, timestamp)


@dataclass(frozen=True)
class Feature:
    name: str
    group: str
    source: str
    formula: str
    kind: str
    evaluate: Callable
    meaning: str
    limitation: str
    decision: str = 'đánh giá theo độ phủ'


IMAGE = 'Thông số ảnh'
CAMERA = 'Thiết bị và thông số chụp'
TIME = 'Thời gian'
GPS = 'GPS'
SOFTWARE = 'Phần mềm xử lý'
QUALITY = 'Tính đầy đủ và nhất quán'


def tags(record, *names):
    return tuple(field(record, name) for name in names)


def has(record, *names):
    return int(any(value is not None for value in tags(record, *names)))


def direct(name, group, tag, meaning, limitation, kind='số', decision='đánh giá theo độ phủ'):
    def read(record):
        value = field(record, tag)
        if tag == 'FocalLengthIn35mmFormat' and value == 0:
            return None
        return numeric(value) if kind == 'số' else value

    return Feature(name, group, f'{FIELDS[tag]} / {tag}', 'Giá trị tag ưu tiên', kind, read, meaning, limitation, decision)


def count(record, group):
    counts = names_by_group(without_layout(record))
    return counts[group] + (counts['GPS'] if group == 'EXIF' else 0)


def device_value(record):
    make, model = tags(record, 'Make', 'Model')
    if isinstance(make, str) and isinstance(model, str) and make.strip() and model.strip():
        return make.strip().casefold(), model.strip().casefold()
    return None


def software_value(record):
    return next((value.strip().casefold() for value in tags(record, 'Software', 'CreatorTool', 'ProcessingSoftware')
                 if isinstance(value, str) and value.strip()), None)


FEATURES = [
    direct('file_size', IMAGE, 'FileSize', 'Quy mô lưu trữ byte.', 'Phụ thuộc độ phân giải và cảnh.', decision='so sánh tương quan'),
    direct('image_width', IMAGE, 'ImageWidth', 'Kiểm tra kích thước khung.', 'Dễ nhận diện nhóm thiết bị.', decision='so sánh tương quan'),
    direct('image_height', IMAGE, 'ImageHeight', 'Kiểm tra kích thước khung.', 'Dễ nhận diện nhóm thiết bị.', decision='so sánh tương quan'),
    direct('orientation', IMAGE, 'Orientation', 'Chỉ dẫn hướng hiển thị.', 'Xuất lại ảnh có thể đặt về mặc định.', 'phân loại'),
    direct('color_space', IMAGE, 'ColorSpace', 'Không gian màu được khai báo.', 'ICC và EXIF có thể mô tả theo cách khác nhau.', 'phân loại'),
    *[Feature(name, IMAGE, source, formula, 'số', partial(dimension_feature, name=name), meaning, limitation)
      for name, source, formula, meaning, limitation in (
          ('aspect_ratio', 'ImageWidth, ImageHeight', 'rộng / cao', 'Tỷ lệ khung.', 'Thay đổi theo chế độ và phép cắt hợp pháp.'),
          ('megapixels', 'ImageWidth, ImageHeight', 'rộng × cao / 10^6', 'Độ phân giải.', 'Tương quan với chiều cao và rộng.'),
          ('bytes_per_pixel', 'FileSize, ImageWidth, ImageHeight', 'byte / (rộng × cao)', 'Mật độ byte của tệp.', 'Phụ thuộc cảnh và cách lưu.'))],
    direct('lens_make', CAMERA, 'LensMake', 'Hãng ống kính khai báo.', 'Điện thoại thường bỏ qua.', 'phân loại'),
    direct('lens_model', CAMERA, 'LensModel', 'Kiểu ống kính khai báo.', 'Ống kính hiếm có thể gây báo động giả.', 'phân loại'),
    direct('focal_length', CAMERA, 'FocalLength', 'Tiêu cự vật lý tính bằng mm.', 'Có thể khác giữa các camera trên cùng máy.'),
    direct('focal_length_35mm', CAMERA, 'FocalLengthIn35mmFormat', 'Tiêu cự tương đương 35 mm từ EXIF.', 'Tương quan với tiêu cự vật lý. Giá trị 0 biểu thị chưa biết.'),
    direct('iso', CAMERA, 'ISO', 'Độ nhạy được khai báo.', 'Ánh sáng khác nhau làm ISO thay đổi hợp pháp.'),
    direct('exposure_time', CAMERA, 'ExposureTime', 'Thời gian phơi sáng tính bằng giây.', 'Cảnh tối hoặc chế độ đêm kéo dài phơi sáng.'),
    direct('f_number', CAMERA, 'FNumber', 'Khẩu độ tương đối.', 'Nhiều camera dùng khẩu cố định.'),
    direct('exposure_compensation', CAMERA, 'ExposureCompensation', 'Bù phơi sáng theo EV.', 'Có thể do người chụp chọn.'),
    direct('flash', CAMERA, 'Flash', 'Mã trạng thái flash.', 'Mã bit cần được giải nghĩa hoặc mã hóa phân loại.', 'phân loại'),
    direct('white_balance', CAMERA, 'WhiteBalance', 'Chế độ cân bằng trắng.', 'Tùy cảnh và chế độ máy.', 'phân loại'),
    direct('metering_mode', CAMERA, 'MeteringMode', 'Chế độ đo sáng.', 'Mặc định khác nhau theo thiết bị.', 'phân loại'),
    direct('exposure_program', CAMERA, 'ExposureProgram', 'Chương trình phơi sáng.', 'Các mã phân loại thiếu tính thứ tự.', 'phân loại'),
    Feature('exposure_value', CAMERA, 'FNumber, ExposureTime', 'log₂(khẩu độ² / giây)', 'số', exposure_value,
            'Tóm tắt cặp thông số phơi sáng.', 'Có thể tương quan mạnh với hai trường nguồn.'),
    Feature('device_model_frequency', CAMERA, 'Make, Model', 'Tần suất cặp hãng–mẫu trong Train', 'số', device_value,
            'Độ phổ biến của mẫu thiết bị.', 'Thiết bị mới, hiếm hoặc mẫu lệch làm tăng báo động giả.', 'hoãn đến Train'),
    Feature('has_timezone', TIME, 'DateTimeOriginal, OffsetTimeOriginal', '1 nếu thời điểm chụp có offset hợp lệ', 'nhị phân',
            lambda r: int(bool((value := timestamp(r, 'DateTimeOriginal', 'OffsetTimeOriginal')) and value.tzinfo)),
            'Xác định khả năng đối chiếu UTC.', 'Máy đời cũ có thể thiếu offset.'),
    Feature('capture_create_diff', TIME, 'DateTimeOriginal, CreateDate và hai offset', 'tạo − chụp, giây', 'số',
            partial(capture_diff, tag='CreateDate', offset_tag='OffsetTimeDigitized'),
            'Độ lệch giữa các đồng hồ nhúng.', 'Nếu cả hai thiếu offset, giả định cùng đồng hồ cục bộ.'),
    Feature('capture_modify_diff', TIME, 'DateTimeOriginal, ModifyDate và hai offset', 'sửa nhúng − chụp, giây', 'số',
            partial(capture_diff, tag='ModifyDate', offset_tag='OffsetTime'),
            'So sánh thời gian lưu trong ảnh.', 'Firmware có thể ghi trễ một cách hợp pháp.'),
    Feature('has_subseconds', TIME, 'SubSecTimeOriginal', '1 nếu tag hiện diện', 'nhị phân',
            lambda r: has(r, 'SubSecTimeOriginal'),
            'Độ chi tiết của dấu thời gian.', 'Phụ thuộc phiên bản firmware.'),
    Feature('gps_capture_diff', GPS, 'GPSDateStamp, GPSTimeStamp, DateTimeOriginal, OffsetTimeOriginal',
            'GPS UTC − thời điểm chụp quy đổi UTC, giây', 'số', gps_capture_diff,
            'Kiểm tra sự phù hợp giữa thời điểm GPS và thời điểm chụp.', 'GPS có thể được ghi trễ hoặc lưu từ lần định vị trước.'),
    Feature('gps_valid', GPS, 'GPSLatitude/Longitude và hai tag Ref', '1 nếu trong miền và có hướng hợp lệ, 0 nếu sai',
            'nhị phân', gps_valid, 'Kiểm tra cặp tọa độ nhúng.', 'Thiếu tọa độ được ghi là null. Cặp hợp lệ vẫn có thể thiếu chính xác.'),
    direct('gps_altitude', GPS, 'GPSAltitude', 'Độ lớn độ cao thô tính bằng mét.', 'Dấu phụ thuộc GPSAltitudeRef. Độ cao chịu ảnh hưởng của sai số và địa lý.', decision='khảo sát thêm'),
    direct('gps_direction', GPS, 'GPSImgDirection', 'Góc hướng được ghi theo độ.', 'Góc tuần hoàn và phụ thuộc GPSImgDirectionRef.', decision='khảo sát thêm'),
    direct('gps_position_error', GPS, 'GPSHPositioningError', 'Sai số vị trí ngang khai báo tính bằng mét.', 'Độ sẵn có phụ thuộc thiết bị.'),
    Feature('has_gps', GPS, 'Nhóm GPS nhúng', '1 nếu có ít nhất một tag GPS', 'nhị phân',
            lambda r: int(count(r, 'GPS') > 0), 'Dấu hiệu có thông tin vị trí.', 'Thiếu GPS là hành vi hợp pháp thường gặp.'),
    Feature('has_software', SOFTWARE, 'Software, CreatorTool, ProcessingSoftware', '1 nếu có một trong ba tag', 'nhị phân',
            lambda r: has(r, 'Software', 'CreatorTool', 'ProcessingSoftware'), 'Có khai báo phần mềm.', 'Giá trị có thể là firmware hoặc trình chỉnh sửa.'),
    Feature('software_frequency', SOFTWARE, 'Software, CreatorTool, ProcessingSoftware', 'Tần suất chuỗi chuẩn hóa trong Train',
            'số', software_value, 'Độ phổ biến của phần mềm khai báo.', 'Nhãn phiên bản mới có thể làm tăng báo động giả.', 'hoãn đến Train'),
    Feature('has_xmp_history', SOFTWARE, 'XMP History và các tag History*', '1 nếu có tag lịch sử', 'nhị phân',
            lambda r: has(r, *[tag for tag in FIELDS if tag.startswith('History')]), 'Có khai báo lịch sử xử lý.', 'Ứng dụng có thể lược bỏ lịch sử.'),
    Feature('metadata_count', QUALITY, 'Tag nhúng', 'Đếm tag có giá trị ngoài nhóm hệ thống và con trỏ bố trí nội bộ',
            'số nguyên', lambda r: embedded_count(names_by_group(without_layout(r))), 'Mức đầy đủ tổng thể.', 'Phụ thuộc phiên bản ExifTool và kiểu máy.'),
    *[Feature(name, QUALITY, group, 'Đếm khóa có giá trị trong nhóm, bỏ con trỏ bố trí nội bộ', 'số nguyên', partial(count, group=group),
              'Mức đầy đủ của nhóm.', 'Có thể bằng 0 ở ảnh tham chiếu và trùng thông tin với biến hiện diện.')
      for name, group in (('exif_tag_count', 'EXIF'), ('gps_tag_count', 'GPS'), ('xmp_tag_count', 'XMP'),
                          ('iptc_tag_count', 'IPTC'), ('makernotes_tag_count', 'MakerNotes'))],
    Feature('missing_metadata_ratio', QUALITY, 'Danh sách trường khảo sát', 'Số trường thiếu / số trường cố định',
            'số', missing_ratio, 'Tỷ lệ vắng mặt trong tập trường cố định.', 'Các trường tùy chọn làm tỷ lệ phụ thuộc thiết bị.'),
    Feature('has_makernotes', QUALITY, 'Nhóm MakerNotes', '1 nếu ExifTool đọc được ít nhất một tag', 'nhị phân',
            lambda r: int(count(r, 'MakerNotes') > 0), 'Mức tương thích metadata riêng của hãng.', 'ExifTool có thể chưa hỗ trợ firmware.'),
    Feature('has_camera_model', QUALITY, 'Model', '1 nếu Model hiện diện', 'nhị phân',
            lambda r: has(r, 'Model'), 'Có khai báo kiểu máy.', 'Model có thể bị loại bỏ hợp pháp.'),
    Feature('has_capture_time', QUALITY, 'DateTimeOriginal', '1 nếu tag hiện diện', 'nhị phân',
            lambda r: has(r, 'DateTimeOriginal'), 'Có thời điểm chụp nhúng.', 'Tag hiện diện vẫn có thể mang giá trị sai.'),
]


def decision(feature, summary):
    if not summary['present']:
        return 'khảo sát thêm vì chưa có dữ liệu'
    if summary['distinct'] <= 1:
        return 'loại khỏi cấu hình pilot vì hằng số'
    if feature.decision != 'đánh giá theo độ phủ':
        return feature.decision
    if summary['rate'] < 0.5:
        return 'khảo sát thêm vì độ phủ dưới 50%'
    return 'giữ ứng viên để xác minh trên Train'
