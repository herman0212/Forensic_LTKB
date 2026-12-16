# Giải thích mã nguồn

- main.py nạp cấu hình một lần cho mỗi lượt phân tích, rồi đọc metadata theo lô. Khối finally băm lại ảnh, kể cả khi ExifTool hoặc mô hình báo lỗi.
- GUI chạy phân tích trong QThread và dùng bản ghi để cập nhật các tab. CLI dùng cùng thủ tục xử lý và xuất tệp.
- Adapter tái sử dụng hàm đặc trưng, phân loại luật và quyết định V3.1-FP. Nếu mã băm mô hình hoặc mã luật sai, adapter dừng nạp.
- Module hỗ trợ giữ các hàm nhỏ cho kiểm tra định dạng, đọc ExifTool, quan hệ dữ liệu và đặc trưng. Điều này cho phép cả ứng dụng và nghiên cứu dùng lại cùng cách đọc ảnh.

Công cụ phát lại dùng cùng bộ phân tích như GUI và CLI. Manifest và mỗi tệp ảnh được kiểm tra SHA-256 trước khi đối chiếu với kết quả đã niêm phong.

[Kiến trúc](ARCHITECTURE.md) · [Đặc trưng](FEATURES.md)
