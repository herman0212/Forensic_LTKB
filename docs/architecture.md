# Kiến trúc Forensic_LTKB

Luồng xử lý là xác minh JPEG → SHA‑256 trước → đọc ExifTool → áp luật và tiền xử lý → Isolation Forest → SHA‑256 sau → báo cáo.

| Tệp xử lý chính | Trách nhiệm |
|---|---|
| core/sha256.py | Đọc byte gốc theo luồng và đối chiếu mã băm. |
| core/exiftool.py | Điều phối đọc ExifTool, kiểm tra JPEG và cung cấp luật metadata. |
| core/isolation_forest.py | Đặc trưng, tiền xử lý Train, lưu mô hình, ngưỡng và suy luận. |

main.py là điểm vào của CLI và GUI. GUI chuyển xử lý sang QThread và hiển thị kết quả sau đối chiếu hash. Các script thực nghiệm đọc JPEG trực tiếp trên manifest đã đóng băng. Các mô-đun nội bộ của giai đoạn dataset được giữ để tương thích với lượt thu đang chạy. Việc gom cấu trúc vật lý thành ba tệp core còn cần nghiệm thu riêng khi có thể chuyển phụ thuộc an toàn.

[Hướng dẫn sử dụng](../README.md) · [Thực nghiệm](experiment_report.md)

## Bổ sung V3

Phiên bản V3 giữ bốn tệp nguồn trong core. main.py điều phối,
core/exiftool.py kiểm tra JPEG và đọc metadata, core/sha256.py đối chiếu byte, core/isolation_forest.py
tạo quan hệ, hồ sơ, ma trận và dự đoán. forensic_support tiếp tục cung cấp các mô-đun tương thích.

Mô hình và minh chứng V3 nằm ở models/v3 và outputs/v3. GUI giữ các tab cũ và IF-V2 mặc định.
IF-V3 dùng riêng theo lựa chọn, báo cấp hồ sơ và số họ hỗ trợ. [Hồ sơ](reference_profile.md).
