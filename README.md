# Forensic_LTKB · Giai đoạn 2

## Forensic_LTKB V2

V2 chỉ lấy ảnh từ VISION và đọc metadata trực tiếp bằng ExifTool. Dữ liệu, đối chứng, mô hình và kết quả V2
nằm riêng tại [dữ liệu V2](dataset/v2/), [mô hình V2](models/v2/) và [minh chứng V2](outputs/v2/).
GUI dùng mô hình V2 khi kết quả đã sẵn sàng, đồng thời vẫn cho phép chọn mô hình V1.
Bảng thực nghiệm V2 so sánh hai mô hình trên cùng một Final Test đã đóng băng.

Chạy GUI bằng .venv từ thư mục gốc dự án.

    .\.venv\Scripts\python.exe main.py

[Nghiệm thu V2](outputs/V2_FINAL_REPORT.md) · [Nghiệm thu lịch sử V1](outputs/FINAL_REPORT.md)

## Tài liệu lịch sử V1

Các mục bên dưới mô tả cấu hình và kế hoạch thu thập của V1.


## Chạy ứng dụng điều tra

**Forensic_LTKB – Image Metadata Forensics** kiểm tra tính toàn vẹn của JPEG và phân tích ngoại lệ metadata trên Windows. Tại gốc dự án:

    .\.venv\Scripts\python.exe -m pip install -r requirements.txt
    .\.venv\Scripts\python.exe main.py

Chọn một hoặc nhiều JPEG, chọn cấu hình, nhấn Phân tích. Năm tab trình bày kết quả, JSON metadata, điểm và ngưỡng Isolation Forest, SHA-256 và thực nghiệm. Có thể xuất JSON hoặc PDF bằng nút ở Tổng quan. Phân tích ảnh chỉ đọc nguồn và không huấn luyện lại.

    .\.venv\Scripts\python.exe main.py "dataset\pilot\D01\D01_I_nat_0137.jpg" --json outputs\anh.json
    .\.venv\Scripts\python.exe -m pytest -ra

Huấn luyện và đánh giá lại trên đúng snapshot đã khóa:

    .\.venv\Scripts\python.exe -m scripts.experiment
    .\.venv\Scripts\python.exe -m scripts.final_charts

Lệnh dùng biên nhận SHA-256 của snapshot hiện có, giữ Train/Validation/Test và ghi đè mô hình thực nghiệm bằng kết quả tái tạo. Nếu tiến hành nghiên cứu mới, cần snapshot mới được kiểm toán và Test độc lập trước khi lựa chọn mô hình. Mặc định GUI dùng cấu hình được chọn trên Validation. Điểm, ngưỡng và luật metadata hỗ trợ điều tra. Xem riêng báo cáo FPR trước khi sử dụng mô hình.

[Báo cáo nghiệm thu](outputs/FINAL_REPORT.md) · [Kiến trúc](docs/architecture.md) · [Thực nghiệm](docs/experiment_report.md) · [Hướng dẫn demo](docs/demo_guide.md) · [Câu hỏi bảo vệ](docs/defense_questions.md)


Mốc A khảo sát JPEG gốc từ VISION bằng ExifTool. Quy trình kiểm tra chữ ký và cấu trúc bao JPEG, tính SHA-256 trước khi gọi ExifTool, đọc metadata JSON theo lô, tính lại SHA-256 và lập báo cáo trên các ảnh đã qua kiểm tra. SHA-256 là minh chứng kiểm tra byte của tệp. Kết quả khảo sát mô tả metadata và hỗ trợ đối chiếu chứng cứ số.

## Chạy trên Windows

Mở PowerShell tại thư mục `Forensic_LTKB`. Dùng Python 3.14 đã kiểm tra cho các phiên bản phụ thuộc được ghim. Cài hoặc giải nén ExifTool theo [hướng dẫn công cụ](tools/exiftool/README.md).
Nếu `python` chưa có trong `PATH`, dùng đường dẫn Python đã cài cho lệnh tạo môi trường. Lần chạy này dùng Python 3.14.3 tại `$env:LOCALAPPDATA\Python\pythoncore-3.14-64\python.exe`.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\tools\exiftool\exiftool.exe -ver
.\.venv\Scripts\python.exe -m scripts.download_dataset
.\.venv\Scripts\python.exe -m scripts.survey_metadata
.\.venv\Scripts\python.exe -m scripts.validate_dataset dataset\manifests\pilot_manifest.json
.\.venv\Scripts\python.exe -m scripts.report_pilot
.\.venv\Scripts\python.exe -m pytest -ra
```

`download_dataset` chọn tối đa 10 JPEG tự nhiên cho mỗi mã trong 10 mã VISION và ghi từng kết quả vào `outputs/stage2/logs/vision_download.json`. Lệnh dùng tối đa hai kết nối và ưu tiên thiết bị đang có ít ảnh. Mã thoát khác 0 báo mục tiêu tải còn thiếu. Với HTTP 429, đợt tải tạm dừng yêu cầu mới và giữ tiến độ để chạy lại sau khi máy chủ cho phép. Có thể chạy khảo sát trên số ảnh đã có trong nhật ký. Chạy đủ ba bước khảo sát, xác minh manifest và báo cáo sau khi kết thúc đợt tải. `--exiftool` cho phép chỉ định đường dẫn ExifTool. `--batch-size` mặc định 20 và `--timeout` mặc định 60 giây mỗi lô.

Lệnh đọc dùng `-j -G0:1:4 -a -s -n`. Nhóm 0 xác định họ tag, nhóm 1 giữ vị trí, nhóm 4 phân biệt bản sao của cùng tag. ExifTool có thể lược tên nhóm dư thừa. `-a` cho phép tag trùng, `-s` giữ tên tag và `-n` trả biểu diễn chưa áp chuyển đổi hiển thị. Bộ đọc từ chối JSON còn khóa trùng. Python dùng `subprocess` với đối số tách riêng và gửi đường dẫn qua argfile UTF-8 với `-charset filename=UTF8`. `-config ''` tránh nạp cấu hình ExifTool cá nhân. [Tài liệu dòng lệnh ExifTool](https://exiftool.sourceforge.net/exiftool_pod.html)

Kiểm tra định dạng đọc SOI, các đoạn đầu tệp, SOF, SOS và tìm EOI. ExifTool xác nhận FileType và báo lỗi ở cấp tệp. Đây là mức kiểm tra cấu trúc bao JPEG để phát hiện nhiều trường hợp đổi đuôi và tải cắt cụt. Phương pháp có thể bỏ sót lỗi bên trong dòng quét vì không giải mã pixel. Bản khảo sát chỉ tính số liệu từ các ảnh có JPEG hợp lệ, đọc thành công và SHA-256 khớp.

## Minh chứng cục bộ

- `dataset/pilot/` chứa các JPEG tải trực tiếp từ VISION. `dataset/manifests/pilot_manifest.json` ghi URL, nhãn, mã thiết bị và SHA-256.
- `outputs/stage2/statistics/` chứa thống kê metadata theo thiết bị, tỷ lệ khả dụng và đối chiếu SHA-256 từng ảnh.
- `outputs/stage2/charts/` chứa ba biểu đồ PNG. `outputs/stage2/reports/` chứa báo cáo khảo sát và nghiệm thu.
- `docs/` chứa báo cáo nguồn, từ điển đặc trưng và thiết kế Mốc B.
- `dataset/source/self_captured/` tiếp nhận ảnh tự chụp khi có dữ liệu thật.

`survey_metadata.py` ghi manifest pilot cùng lần chạy với thống kê và báo cáo hash để các tệp dùng chung tập quan sát đã kiểm tra. Các thư mục phân vùng và lệnh tạo bản dẫn xuất thuộc Mốc B.

Matplotlib dùng Pillow qua phụ thuộc để xuất PNG. Mọi tag JPEG được trích xuất bằng ExifTool. Tệp JPEG, manifest, metadata thô, thống kê có thể chứa GPS và nhật ký cục bộ đã được đưa vào `.gitignore`. `tests/fixtures/minimal.jpg` là ảnh 8 × 8 tạo riêng cho pytest. Mốc B, chia tập thật, tạo bản đối chứng, Isolation Forest và GUI đang chờ các mốc triển khai tương ứng.

## Tái tạo dữ liệu Mốc B

Mở PowerShell tại gốc Forensic_LTKB và dùng Python trong môi trường mới. Danh sách VISION có 900 ảnh mục tiêu, gồm 100 ảnh pilot dành cho Train. Có thể chạy lệnh điều phối toàn bộ hoặc chạy từng lệnh theo thứ tự.

    .\.venv\Scripts\python.exe -m scripts.run_stage_b

    .\.venv\Scripts\python.exe -m scripts.collect_vision
    .\.venv\Scripts\python.exe -m scripts.build_stage_b
    .\.venv\Scripts\python.exe -m scripts.collect_social
    .\.venv\Scripts\python.exe -m scripts.build_stage_b
    .\.venv\Scripts\python.exe -m pytest -ra
    .\.venv\Scripts\python.exe -m scripts.report_stage_b

Dùng --limit N khi muốn giới hạn một lượt tải. Các bản social chỉ vào manifest sau khi khớp URL và mã ảnh theo quy ước VISION, cùng với SHA-256 của hai bản. Các mục không xác minh được được giữ riêng trong nhật ký kiểm toán. Những bản dẫn xuất đã xác minh được dùng lại nếu SHA-256 còn khớp, và tiếp tục được kiểm tra trong lần nghiệm thu mới. Khi dùng Pillow để tạo đối chứng công việc hợp pháp, ExifTool vẫn là công cụ duy nhất đọc metadata.

[Nghiệm thu di chuyển](outputs/migration_report.md) · [Thiết kế Mốc B](docs/dataset_design.md) · [Báo cáo Mốc B](outputs/stage2/milestone_b/stage2_final_report.md)

## Theo dõi đợt thu VISION dài

Tiến trình điều phối chạy với tối đa hai kết nối và lưu từng JPEG khi xác thực xong. Trạng thái phiên tại [collection_run.json](outputs/stage2/milestone_b/collection_run.json), kết quả theo URL tại [vision_collection.json](outputs/stage2/milestone_b/vision_collection.json) và lịch sử tại [collection_stdout.log](outputs/stage2/milestone_b/collection_stdout.log). Báo cáo nghiệm thu cập nhật theo lô. Chờ kết thúc lượt hiện tại trước khi chạy một lệnh thu khác để tránh hai tiến trình ghi cùng nhật ký.

Khi bổ sung ảnh tự chụp, dùng thư mục [dataset/source/self_captured](dataset/source/self_captured/README.md) và cấu trúc mã máy/phiên chụp. Công cụ đọc tag trực tiếp từ JPEG, giữ cùng mã máy trong một phân vùng, và đưa những ảnh đủ căn cứ vào lần dựng kế tiếp.

## Forensic_LTKB V3

V3 bổ sung đặc trưng quan hệ, hồ sơ tham chiếu theo mẫu, theo hãng
và toàn cục, với cross-fitting theo họ ảnh. V2 vẫn là lựa chọn mặc định. Chọn **IF-V3 · thực nghiệm** trong GUI
hoặc thêm --model IF-V3 khi phân tích JPEG từ CLI.

    .\.venv\Scripts\python.exe main.py

[Báo cáo V3](outputs/V3_FINAL_REPORT.md) · [Hồ sơ tham chiếu](docs/reference_profile.md) ·
[Chẩn đoán V2](outputs/v3/root_cause_analysis.md) · [Hướng dẫn trình diễn](docs/demo_guide.md).
