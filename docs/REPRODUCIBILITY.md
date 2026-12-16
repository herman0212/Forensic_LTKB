# Khôi phục và tái lập nghiên cứu

Bản demo chạy với mô hình đóng băng và một cấu hình V3.1-FP. Nghiên cứu lưu riêng trên máy đã bàn giao tại D:\Forensic_LTKB_Archive. Thư mục snapshot lưu hình ảnh, manifest, mô hình, mã trước tinh gọn, kiểm thử và báo cáo lịch sử. manifest_sha256.json chứa mã băm và kích thước từng tệp. Không chép dữ liệu nghiên cứu vào bản clone để chạy demo.

Để đối chiếu các điểm và quyết định đã khóa, định vị thư mục snapshot có các thư mục dataset, models và outputs, sau đó dùng lệnh sau trong môi trường cài demo.

~~~powershell
.\.venv\Scripts\python.exe .\scripts\replay_sealed.py 'D:\Forensic_LTKB_Archive\snapshot'
~~~

Để tái lập quy trình cũ, tạo một thư mục mới từ bản sao snapshot. Có thể dùng Git worktree ở tag before-v31fp-only-20261216, rồi cấp các hiện vật đã xác minh từ snapshot vào worktree theo đường dẫn tương đối gốc. Thư mục models trong bản vận hành chứa bản niêm phong dùng cho demo. Hãy dùng thư mục làm việc riêng cho thí nghiệm lịch sử.

[Thực nghiệm](EXPERIMENTS.md) · [Nghiệm thu](FINAL_ACCEPTANCE_REPORT.md)
