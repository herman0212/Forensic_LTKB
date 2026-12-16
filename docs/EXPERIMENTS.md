# Kiểm thử độc lập V3.1-FP

Tập kiểm thử gồm 60 JPEG từ 20 họ VISION độc lập với dữ liệu phát triển. Mỗi họ có một ảnh nguồn, một ảnh can thiệp và một ảnh xử lý hợp pháp. Nhóm tham chiếu gồm 40 ảnh nguồn và ảnh xử lý hợp pháp. Manifest, mô hình, luật và ngưỡng được niêm phong trước khi chấm.

| Nhãn thực tế | Dự đoán tham chiếu | Dự đoán can thiệp |
| --- | ---: | ---: |
| Tham chiếu | 38 (TN) | 2 (FP) |
| Can thiệp | 10 (FN) | 10 (TP) |

| Chỉ số | Kết quả |
| --- | ---: |
| Precision | 83,33% |
| Recall | 50,00% |
| F1-score | 62,50% |
| Accuracy | 80,00% |
| FPR | 5,00% |
| Balanced Accuracy | 72,50% |
| ROC-AUC | 0,8856 |

ROC-AUC dùng thứ hạng kết hợp. Trường hợp luôn được luật cảnh báo có hạng cao nhất. Trường hợp luôn được luật phân loại âm có hạng thấp nhất. Các trường hợp phụ thuộc điểm được sắp theo điểm Isolation Forest. Kết quả phản ánh cả luật và mô hình trên tập độc lập này.

Có 10 ảnh can thiệp bị bỏ sót. Hiệu quả trên 20 họ ảnh cần được diễn giải trong phạm vi dữ liệu VISION đã kiểm thử. Cảnh báo hỗ trợ sàng lọc và đối chiếu metadata cùng bằng chứng khác.

[Bảng chỉ số](../config/experiments.json) · [Cách phát lại](REPRODUCIBILITY.md)
