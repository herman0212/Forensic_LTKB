# Đọc mã nguồn để trình bày

1. main.py kiểm tra JPEG, lưu hash trước, gọi ExifTool theo lô rồi áp luật và mô hình. Khối finally tính hash cuối kể cả khi một bước bị lỗi.
2. core/sha256.py dùng hashlib.file_digest để đọc theo luồng. Trạng thái PASS yêu cầu đủ hai mã băm khớp nhau.
3. core/exiftool.py gọi ExifTool chế độ đọc, dùng JSON theo nhóm, kiểm tra thời gian theo offset có sẵn và kiểm tra GPS theo miền hợp lệ. Cảnh báo luật có mã, giá trị và giải thích.
4. core/isolation_forest.py học trung vị và tần suất từ Train. Schema lưu thứ tự cột. Điểm ngoại lệ bằng âm của score_samples. Ngưỡng đến từ Validation. So sánh tứ phân vị chỉ là giải thích bổ sung.
5. gui/main_window.py thực hiện phân tích qua QThread để giao diện tiếp tục phản hồi. Báo cáo JSON và PDF là đầu ra riêng của lần phân tích.
6. scripts/experiment_data.py đóng băng manifest và scripts/experiment.py cố định mô hình, đối chứng và ngưỡng trước khi suy luận trên Test.

## Bổ sung V3

Trong extract_v3_features, độ lệch thời gian chỉ tính khi hai mốc cùng có offset
hoặc cả hai là giờ cục bộ. GPS UTC chỉ đối chiếu giờ chụp đã có offset.
build_reference_profile tạo thống kê từ Train. cross_fit_profiles bỏ toàn bộ họ ảnh đang biểu diễn khỏi
tập tính thống kê của phần đó. apply_reference_profile tra lần lượt mẫu, hãng và toàn cục.

Tiền xử lý lưu thứ tự cột, trung vị và mã hóa trong biên nhận mô hình. calculate_anomaly_score lấy số đối của
score_samples. predict_anomaly trả điểm, ngưỡng, luật đã diễn giải riêng, số mẫu hồ sơ và cảnh báo thiếu dữ liệu.
[Hồ sơ](reference_profile.md).
