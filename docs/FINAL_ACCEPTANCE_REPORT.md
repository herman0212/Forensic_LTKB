# Biên bản nghiệm thu Forensic_LTKB

`run.bat` khởi chạy V3.1-FP. Isolation Forest nhận 22 cột theo thứ tự đã niêm phong, với ngưỡng `0.5460054696191579`. Ứng dụng kết hợp điểm Isolation Forest và luật metadata, rồi đối chiếu SHA-256 trước và sau phân tích.

| Hạng mục | Kết quả |
| --- | --- |
| Kiểm thử vận hành | 37/37 pytest đạt |
| GUI PySide6 | Phân tích 7 JPEG VISION và đối chiếu toàn vẹn trên từng ảnh |
| Báo cáo phân tích | Xuất JSON và PDF từ GUI |
| Kiểm thử độc lập | Phát lại đúng 60 JPEG từ 20 họ. Khớp nhãn, điểm, quyết định và SHA-256 |
| Suy luận | Mô hình, bộ tiền xử lý, hồ sơ và chính sách theo biên nhận SHA-256 |

Kết quả trên tập độc lập có TP = 10, TN = 38, FP = 2, FN = 10. Recall là 50% và FPR là 5%. ROC-AUC 0,8856 dựa trên thứ hạng kết hợp luật và điểm Isolation Forest. Kết quả hỗ trợ sàng lọc chứng cứ.

[Thực nghiệm](EXPERIMENTS.md) · [Cách phát lại](REPRODUCIBILITY.md) · [Trình diễn](DEMO_GUIDE.md)
