# Hồ sơ metadata tham chiếu V3

Hồ sơ tóm tắt ảnh tham chiếu từ Train. Toàn cục có mọi ảnh Train. Hồ sơ theo hãng và theo hãng–mẫu được
tạo khi đủ số **họ ảnh** hỗ trợ. Hai mức 6 và 10 họ được so sánh trong Train/Validation, mức được chọn có
trong biên nhận. Mỗi trường số cần ít nhất 5 giá trị quan sát ở cấp được dùng. Tra lần lượt mẫu, hãng và toàn cục.
Thiếu mẫu máy chỉ làm thay đổi cấp đối chiếu.

- Trung vị chia đôi phân bố. Q1 và Q3 là các phân vị 25% và 75%. IQR bằng Q3 trừ Q1.
- MAD là trung vị khoảng cách tuyệt đối đến trung vị. IQR và MAD giảm ảnh hưởng của giá trị cực đoan.
- Khoảng quan sát, độ phủ theo tag và tần suất nhóm phân loại được lưu để giải thích hồ sơ.
- Sai lệch số dùng log(1 + |x − trung vị| / max(IQR, 1,4826 × MAD)), giới hạn ở 12. Khi thang đo bằng 0,
  ghi 0 nếu bằng tham chiếu trong dung sai và 1 nếu khác. Thiếu giá trị hoặc thiếu hồ sơ cấp trường được lưu null.
- Cross-fitting chia các họ Train vào năm phần cố định bằng SHA-256 của ID họ. Mỗi ảnh Train lấy đặc trưng từ các
  phần còn lại. Validation và chế độ phân tích ảnh dùng hồ sơ cuối học trên toàn bộ Train.
- Tên hãng và mẫu dùng để tra hồ sơ. Các cột mô hình không chứa tên thiết bị, phân vùng, nhãn hay mã ảnh.
  Giá trị thiếu hợp pháp có thể ảnh hưởng điểm ngoại lệ, nên cần đọc cùng tình trạng hỗ trợ của hồ sơ.

[Hồ sơ cuối](../outputs/v3/profiles/reference_profile.json) ·
[Đối chiếu họ cross-fitting](../outputs/v3/profiles/cross_fit.json) ·
[Biên nhận hiệu chỉnh](../outputs/v3/training/selection_frozen.json).
