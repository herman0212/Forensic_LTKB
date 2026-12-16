# Hướng dẫn sử dụng minh chứng
Tra mã EV trong EVIDENCE_INDEX.md hoặc Excel để mở tệp nguồn, biết thực nghiệm và đối chiếu SHA-256. Khi đưa hình vào báo cáo, giữ tên hình và mã EV. Với ảnh chụp GUI, rà lại thông tin GPS và đường dẫn trước khi chia sẻ ra ngoài nhóm nghiên cứu.

Tập hợp văn bản chính nằm trong Chuong_3_Thuc_nghiem.docx. PDF là bản đọc và Markdown là bản chỉnh sửa. Dùng Phu_luc_Ket_qua_60_anh.xlsx để lọc theo họ, nhãn và kết quả. Dùng Bang_tong_hop_ket_qua.xlsx cho bảng chỉ số, phân nhóm, đối chiếu SHA-256, thí nghiệm cặp ảnh và thống kê hiệu năng.

Lệnh phát lại có tại scripts/replay_sealed.py trong dự án. Kết quả từng ảnh từ lượt chạy mới lưu tại 12_independent_evaluation/predictions_60.json. Tập ảnh vẫn nằm trong dataset/independent của dự án. Khi tái hiện biểu đồ, dùng điểm, thứ hạng kết hợp và thời gian từ CSV nguồn.

manifest_sha256.json bao phủ toàn bộ tệp trong gói trừ chính manifest để tránh tự tham chiếu. Các tệp ảnh JPEG thực nghiệm đã được đối chiếu riêng bằng Get-FileHash. Không chọn mẫu đánh giá theo hình trích dẫn minh họa.
