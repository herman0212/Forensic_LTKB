# Phát lại kiểm thử độc lập

Bản bàn giao cục bộ cung cấp 60 JPEG từ 20 họ VISION và minh chứng đã niêm phong trong `dataset/independent/`. Thư mục `images/` đặt tên JPEG theo `image_id`. Manifest gốc vẫn giữ các đường dẫn nguồn thời điểm nghiên cứu. Các tệp JSON chứa manifest, dự đoán, biên nhận SHA-256, biên nhận quy trình và bằng chứng kiểm tra nguồn. Bộ bàn giao dùng lại mô hình đã huấn luyện.

Từ thư mục gốc của bản đã cài đặt, chạy lệnh sau.

~~~powershell
.\.venv\Scripts\python.exe .\scriptseplay_sealed.py
~~~

Để xuất JSON, thêm `--json` cùng đường dẫn của tệp đầu ra trong một thư mục đã tồn tại. Để đọc bản sao bộ dữ liệu theo cùng cấu trúc, dùng `--dataset` cùng đường dẫn. Script đối chiếu SHA-256 của manifest, kiểm tra 20 họ và đối chiếu nhãn, điểm, quyết định và SHA-256 từng ảnh. Sau đó script tính lại các chỉ số và đối chiếu với số liệu đã niêm phong.

[Thực nghiệm](EXPERIMENTS.md) · [Nghiệm thu](FINAL_ACCEPTANCE_REPORT.md)
