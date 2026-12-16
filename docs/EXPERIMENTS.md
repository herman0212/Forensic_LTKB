# Phương pháp và kết quả thực nghiệm

Mô hình IF-V3.1 dùng ảnh gốc Train. Validation chọn cấu hình phân cấp ưu tiên Recall dưới giới hạn FPR 10%. Manifest, rừng, luật và ngưỡng được niêm phong trước khi mở tập độc lập. Tập cuối dùng 20 họ JPEG VISION mới, mỗi họ gồm ảnh gốc, bản can thiệp và một xử lý hợp pháp. Hồi quy 97/3 chỉ đối chiếu ba ca đã biết.

Kết quả trên mẫu mới của V3.1-FP có TP 10, TN 38, FP 2 và FN 10. Trên cùng mẫu, V3.1 công bố có TP 11, TN 35, FP 5 và FN 9. Khoảng bootstrap ghép cặp theo họ 95% cho thay đổi Recall là từ −15 đến 0 điểm phần trăm. Bản demo sử dụng cấu hình kết hợp V3.1-FP.

Hồ sơ từng mẫu và các manifest giữ cục bộ ở outputs/v3_1_fp. Phân tích và tái lập lịch sử dùng tag before-v31fp-only-20261216 cùng bản sao dataset, mô hình và outputs đầy đủ. Tập độc lập đã công bố không dùng để chọn lại ngưỡng.

[Bảng thực nghiệm](../README.md#kết-quả-thực-nghiệm) · [Dữ liệu tổng hợp](../config/experiments.json)
