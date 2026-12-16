# Kiến trúc hệ thống

| Thành phần | Vai trò |
| --- | --- |
| main.py | Điểm vào GUI/CLI, điều phối lô JPEG, báo cáo JSON/PDF |
| core/sha256.py | Mã băm luồng byte và đối chiếu |
| core/exiftool.py | Kiểm tra JPEG, trích xuất theo lô và luật metadata cơ sở |
| core/isolation_forest.py | Hồ sơ, tiền xử lý và chấm Isolation Forest |
| forensic_support/demo_profile.py | Kiểm tra niêm phong và chuyển kết quả V3.1-FP sang định dạng báo cáo chung |
| gui/main_window.py | Chọn cấu hình, luồng phân tích nền, năm tab và nút xuất |
| config/ | Chính sách niêm phong và chỉ số đã tổng hợp từ hai tập đánh giá |
| scripts/ | Chuẩn bị dữ liệu, huấn luyện và đánh giá phục vụ tái lập kết quả |

Điểm IF và dấu hiệu luật có trường riêng trong bản ghi. GUI dùng cùng bản ghi với CLI. Xuất báo cáo dùng tệp tạm và kiểm tra đường đích khác ảnh nguồn.

[Sơ đồ luồng phân tích](../README.md#kiến-trúc-hệ-thống)
