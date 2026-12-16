# Giải thích mã nguồn

- main.py nạp cấu hình một lần cho mỗi lượt phân tích, rồi đọc metadata theo lô. Khối finally băm lại ảnh, kể cả khi ExifTool hoặc mô hình báo lỗi.
- GUI chạy phân tích trong QThread và dùng bản ghi để cập nhật các tab. CLI dùng cùng thủ tục xử lý và xuất tệp.
- Adapter tái sử dụng hàm đặc trưng, phân loại luật và quyết định V3.1-FP. Nếu mã băm mô hình hoặc mã luật sai, adapter dừng nạp.
- Module hỗ trợ giữ các hàm nhỏ cho kiểm tra định dạng, đọc ExifTool, quan hệ dữ liệu và đặc trưng. Điều này cho phép cả ứng dụng và nghiên cứu dùng lại cùng cách đọc ảnh.

Mã nghiên cứu đã niêm phong có thể chạy từ tag before-v31fp-only-20261216 với các hiện vật nghiên cứu cục bộ tương ứng. Dùng worktree riêng nếu cần chạy lại các thủ tục đối chiếu phiên bản cũ.

[Kiến trúc](ARCHITECTURE.md) · [Đặc trưng](FEATURES.md)
