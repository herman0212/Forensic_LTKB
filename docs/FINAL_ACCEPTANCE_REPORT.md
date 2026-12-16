# Biên bản nghiệm thu Forensic_LTKB

| Tiêu chí | Trạng thái |
| --- | --- |
| DEVELOPMENT_STATUS | COMPLETED |
| MODEL_OPTIMIZATION | FROZEN |
| CODE_CLEANUP | COMPLETED |
| README_STATUS | COMPLETED |
| SOFTWARE_ACCEPTANCE | PASS |
| DATA_INTEGRITY | PASS |
| DEMO_STATUS | READY |
| SCIENTIFIC_LIMITATIONS | DOCUMENTED |

- Điểm vào duy nhất là run.bat và main.py. IF-V2 là mặc định. V3.1-FP dùng chung cửa sổ, đường phân tích và bộ xuất.
- GUI mở bằng run.bat trong chế độ offscreen. Năm tab hiển thị được. Sáu lượt phân tích gồm một ảnh tham chiếu, một ảnh can thiệp và một ảnh xử lý hợp pháp cho mỗi cấu hình. Tất cả khớp SHA-256. Các nút GUI xuất JSON và PDF cho đủ ba ảnh.
- Phát lại 60 ảnh độc lập và 100 ảnh hồi quy V3.1-FP. Phát lại 96 ảnh Test của IF-V2. Điểm và quyết định khớp hồ sơ đã lưu với dung sai điểm 10⁻¹².
- Kiểm tra 145 tệp niêm phong, 56 tệp mã nguồn V3 và biên nhận lưu trữ V3.1. Bản mã nguồn trước chuẩn hóa được bảo toàn bằng tag before-final-demo-20261216. Các artifact nghiên cứu giữ đường dẫn lịch sử.
- Pytest đạt 77/77. Kiểm chứng cài đặt dùng mã nguồn ở cây sạch, môi trường ảo mới, ExifTool 13.68 và gói riêng chứa hai mô hình. Hai cấu hình chạy trên cùng một JPEG kiểm thử và cho báo cáo JSON có SHA-256 khớp.

Recall của V3.1-FP trên tập độc lập là 50%. Kết quả hồi quy ba ca dương chỉ đo các lỗi đã biết. SHA-256 xác nhận tính toàn vẹn byte của tệp. Các dấu hiệu metadata hỗ trợ sàng lọc và đối chiếu bằng chứng khác.

[Báo cáo thực nghiệm](EXPERIMENTS.md) · [Hướng dẫn trình diễn](DEMO_GUIDE.md) · [Bảng chỉ số](../config/experiments.json)
