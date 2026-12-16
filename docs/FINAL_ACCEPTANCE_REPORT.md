# Biên bản nghiệm thu Forensic_LTKB

Demo sử dụng V3.1-FP qua `run.bat`. Isolation Forest nhận đúng 22 cột theo thứ tự đã niêm phong và dùng ngưỡng 0,5460054696191579. Quyết định sàng lọc kết hợp điểm Isolation Forest và luật nhất quán metadata. Giao diện gồm năm tab và hỗ trợ phân tích theo lô.

| Hạng mục | Kết quả |
| --- | --- |
| Kiểm thử vận hành | 37/37 pytest đạt |
| Giao diện PySide6 | Mở bằng `run.bat` ở chế độ offscreen. Phân tích 7 ảnh VISION và xác minh SHA-256 từng ảnh |
| Báo cáo | Xuất JSON, kiểm tra nội dung và mở lại đủ 16 trang PDF |
| Phát lại kiểm thử độc lập | Khớp nhãn, điểm, quyết định và SHA-256 trên 60/60 ảnh |
| Phát lại hồi quy | Khớp nhãn, điểm, quyết định và SHA-256 trên 100/100 ảnh |
| Lưu trữ nghiên cứu | 3.437 tệp được đối chiếu SHA-256 tại `D:\Forensic_LTKB_Archive` |

Sai số tuyệt đối cho phép khi đối chiếu điểm là 10⁻¹². Kiểm thử độc lập cho TP = 10, TN = 38, FP = 2, FN = 10, Recall 50% và FPR 5%. Tập hồi quy cho TP = 3, TN = 90, FP = 7 và FN = 0. Hồi quy kiểm tra ba lỗi đã biết. Cảnh báo metadata hỗ trợ sàng lọc chứng cứ và cần đối chiếu nguồn khác trước khi kết luận.

Git tag `before-v31fp-only-20261216` xác định bản mã trước tinh gọn. Mô hình và ảnh VISION trong gói bàn giao được cung cấp riêng tại máy nghiệm thu.

[Thực nghiệm](EXPERIMENTS.md) · [Khôi phục và tái lập](REPRODUCIBILITY.md) · [Trình diễn](DEMO_GUIDE.md)
