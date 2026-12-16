# Forensic_LTKB – Image Metadata Forensics

## Giới thiệu

Forensic_LTKB hỗ trợ điều tra số trên ảnh JPEG. Ứng dụng đọc metadata gốc, kiểm chứng tính toàn vẹn của tệp trong lượt phân tích và sàng lọc các dấu hiệu khác thường. Hai cấu hình có trong cùng một giao diện. IF-V2 là mặc định. V3.1-FP là cấu hình kết hợp điểm Isolation Forest và luật metadata để trình diễn và nghiên cứu.

## Chức năng chính

- Chọn một hoặc nhiều JPEG, kiểm tra định dạng và đối chiếu SHA-256 trước và sau phân tích.
- Xem thiết bị, thời gian, GPS, các nhóm EXIF, XMP, IPTC và các nhóm mà ExifTool thực tế đọc được.
- Xem điểm thống kê, ngưỡng, các cột đầu vào, dấu hiệu từ luật và kết luận sàng lọc.
- Đối chiếu kết quả kiểm thử độc lập và hồi quy, rồi xuất báo cáo JSON hoặc PDF.

## Công nghệ sử dụng

| Công nghệ | Vai trò |
| --- | --- |
| Python 3.14 x64 và PySide6 | Điều phối xử lý và giao diện Windows |
| ExifTool 13.68 | Đọc metadata JPEG theo nhóm và giữ các khai báo trùng |
| SHA-256 | Tính và đối chiếu dấu vân tay byte |
| Scikit-learn, NumPy, SciPy và Joblib | Suy luận Isolation Forest, xử lý vector, thống kê và nạp mô hình |
| Pillow | Xác nhận JPEG đọc được |
| Matplotlib | Vẽ phân bố điểm trên giao diện |
| ReportLab, pypdf và pytest | Tạo PDF, kiểm tra tệp xuất và chạy kiểm thử |

## Kiến trúc hệ thống

~~~mermaid
flowchart TD
  GUI["Giao diện PySide6"] --> APP["main.py · điều phối"]
  CLI["Dòng lệnh"] --> APP
  APP --> JPEG["Kiểm tra JPEG"]
  JPEG --> HASH1["SHA-256 trước"]
  HASH1 --> EXIF["ExifTool · trích xuất metadata"]
  EXIF --> ANALYSIS["Đặc trưng, Isolation Forest và luật"]
  ANALYSIS --> HASH2["SHA-256 sau"]
  HASH2 --> RESULT["Kết quả và xuất JSON hoặc PDF"]
~~~

Ba module nghiệp vụ là `core/sha256.py`, `core/exiftool.py` và `core/isolation_forest.py`. Adapter trong `forensic_support/demo_profile.py` đưa cấu hình V3.1-FP vào cùng quy trình báo cáo. [Kiến trúc](docs/ARCHITECTURE.md) · [Giải thích mã](docs/CODE_EXPLANATION.md)

## Quy trình hoạt động

Chọn JPEG → kiểm tra định dạng → SHA-256 trước → ExifTool → xử lý đặc trưng → đánh giá bằng Isolation Forest và luật → tổng hợp → SHA-256 sau → hiển thị hoặc xuất báo cáo. Kết quả của từng ảnh ghi trạng thái lỗi riêng. Bước băm sau vẫn được thực hiện nếu bước đọc metadata hoặc chấm điểm gặp lỗi.

## Phương pháp nghiên cứu

Isolation Forest dựng các cây chia ngẫu nhiên trên dữ liệu Train. Điểm của chương trình là âm của `score_samples`. Điểm cao hơn thể hiện ảnh khác biệt hơn trong không gian đặc trưng. Hồ sơ tham chiếu V3.1-FP dùng cặp hãng–mẫu đủ số họ ảnh, đối chiếu với hồ sơ toàn cục khi cần và tiếp tục ghi nhận mâu thuẫn thiết bị.

V3.1-FP giữ riêng kết quả IF và bằng chứng từ luật. Cấu hình phân cấp chọn trên Validation phát cảnh báo khi gặp lỗi cấu trúc, dấu hiệu có đủ căn cứ rà soát hoặc điểm IF vượt ngưỡng. Dữ liệu thiếu, giá trị hiếm và dấu hiệu xử lý có thể được ghi để đối chiếu. Ngưỡng V3.1-FP là **0,5460054696191579**, IF-V2 là **0,5827796555793067**. [Danh sách cột thực nhận](docs/FEATURES.md) · [Cấu hình V3.1-FP](config/fp_policy.json)

## Bộ dữ liệu

Nghiên cứu dùng JPEG VISION của Shullani, Fontani, Iuliani, Al Shaya và Piva. Tập kiểm thử độc lập của V3.1-FP gồm **60 JPEG từ 20 họ mới**. Mỗi họ có một ảnh nguồn, một bản can thiệp và một bản xử lý hợp pháp. Bốn thao tác hợp pháp là thêm chú thích, ghi lại thông tin phần mềm, xuất lại JPEG và xóa GPS vì quyền riêng tư. Tập hồi quy gồm 97 ảnh tham chiếu và ba bản sao can thiệp thời gian, GPS và thiết bị.

Ảnh cùng nguồn và ảnh dẫn xuất đi cùng một phân vùng. SHA-256, mã nguồn ảnh, quan hệ cha–con và pHash được dùng để kiểm tra chồng lấn. pHash chỉ phục vụ kiểm toán dataset. Điều khoản VISION là CC BY-SA 4.0, ghi công nhóm tác giả và CSP Lab., Đại học Florence. Khi chia sẻ ảnh hoặc bản chuyển thể cần ghi công, nêu thay đổi và tuân thủ điều khoản giấy phép. Dataset, metadata GPS và dự đoán từng ảnh lưu tại kho nghiên cứu cục bộ. [Nguồn và điều khoản VISION](https://lesc.dinfo.unifi.it/VISION/README.txt) · [Bài báo VISION](https://link.springer.com/article/10.1186/s13635-017-0067-2)

## Kết quả thực nghiệm

Hai bảng đo **V3.1-FP kết hợp**. Cột điểm của IF độc lập và kết quả IF-V2 là các kết quả khác.

### Kiểm thử độc lập · 60 JPEG

| Chỉ số | Kết quả |
| --- | ---: |
| Precision | 83,33% |
| Recall | 50,00% |
| F1-score | 62,50% |
| Accuracy | 80,00% |
| FPR | 5,00% |
| Balanced Accuracy | 72,50% |
| ROC-AUC | 0,8856 |

TP = 10, TN = 38, FP = 2, FN = 10.

### Hồi quy có kiểm soát · 97 ảnh tham chiếu và 3 ngoại lệ

| Chỉ số | Kết quả |
| --- | ---: |
| Precision | 30,00% |
| Recall | 100% |
| F1-score | 46,15% |
| Accuracy | 93,00% |
| FPR | 7,22% |

TP = 3, TN = 90, FP = 7, FN = 0. Ba ca hồi quy dùng để kiểm tra hành vi đã biết. [Phương pháp thực nghiệm](docs/EXPERIMENTS.md) · [Bảng số liệu](config/experiments.json)

## Cấu trúc thư mục

~~~text
Forensic_LTKB/
├── main.py               Điều phối GUI, CLI và báo cáo
├── core/                 SHA-256, ExifTool và Isolation Forest
├── gui/                  Giao diện PySide6
├── forensic_support/     Adapter và các hàm hỗ trợ dùng lại
├── config/               Chính sách đã khóa và bảng số liệu tổng hợp
├── scripts/ và tests/    Tái lập nghiên cứu và kiểm thử
├── docs/                 Tài liệu trình diễn, kiến trúc và nghiệm thu
├── tools/exiftool/       ExifTool và tài liệu cài
├── models/               Mô hình cục bộ, cấp qua gói chạy riêng
├── dataset/              Dataset nghiên cứu cục bộ
├── demo_samples/         Ảnh trình diễn cục bộ
├── outputs/              Minh chứng và bộ hồ sơ nghiên cứu cục bộ
└── requirements.txt, pytest.ini, setup.bat, run.bat, .gitignore
~~~

## Cài đặt trên Windows x64

1. Cài Python 3.14 x64, bật Python Launcher hoặc thêm Python vào PATH. Đăng nhập GitHub bằng tài khoản có quyền đọc kho riêng tư.
2. Clone mã nguồn.

   ~~~powershell
   git clone https://github.com/herman0212/Forensic_LTKB.git
   cd Forensic_LTKB
   ~~~

3. Lấy `Forensic_LTKB-models.zip` và tệp `.sha256` từ thư mục `outputs/final_demo/` của bản bàn giao cục bộ, rồi chép sang máy trình diễn. Đối chiếu `Get-FileHash .\Forensic_LTKB-models.zip` với giá trị `7b28492be0e70aafc06215469bd1a84b84a46fdffcb9df62df3fe5ee4a07054e` và giải nén vào thư mục gốc của bản clone. Gói chứa `models/v2/IF-V2.joblib`, `models/v3_1/IF-V3.1.joblib` và hai biên nhận đi kèm. Kho GitHub lưu mã nguồn. Gói mô hình được bàn giao riêng để dùng lại đúng các mô hình đã kiểm chứng.
4. Đặt ExifTool Windows x64 13.68 vào `tools/exiftool/`, gồm `exiftool.exe` và thư mục `exiftool_files` ở cạnh nhau. Có thể dùng ExifTool trên PATH. [Hướng dẫn và SHA-256 của ExifTool](tools/exiftool/README.md)
5. Chạy `setup.bat` để tạo `.venv`, cài phụ thuộc và kiểm tra hai mô hình. Chạy `run.bat` để mở giao diện. Một JPEG có sẵn hoặc fixture `tests/fixtures/minimal.jpg` đủ để thử luồng phân tích. Ảnh trong `demo_samples/` thuộc bộ hồ sơ trình diễn cục bộ.

~~~powershell
.\setup.bat
.\run.bat --check
.\run.bat
~~~

## Sử dụng

1. Chọn JPEG và cấu hình **IF-V2** hoặc **V3.1-FP**.
2. Chọn **Phân tích**. Xem thông tin thiết bị, thời gian và GPS ở **Tổng quan**.
3. Dùng **Metadata** để lọc theo nhóm hoặc xem JSON gốc. Xem SHA-256 trong **Tính toàn vẹn**.
4. Mở **Dấu hiệu bất thường** để xem điểm, ngưỡng, đặc trưng và luật. Kết luận là **Không phát hiện dấu hiệu bất thường**, **Phát hiện dấu hiệu bất thường**, hoặc **Cần kiểm tra bổ sung**.
5. Dùng **Xuất JSON** hoặc **Xuất PDF**. Báo cáo xuất từ ảnh có GPS có thể chứa tọa độ.

~~~powershell
.\run.bat .\tests\fixtures\minimal.jpg --model V3.1-FP --json .\outputs\demo.json
~~~

![Tab Thực nghiệm trong giao diện Forensic_LTKB](docs/demo.png)

[Hướng dẫn trình diễn](docs/DEMO_GUIDE.md)

## Kiểm thử

~~~powershell
.\.venv\Scripts\python.exe -m pytest -ra -p no:cacheprovider
~~~

Bộ kiểm thử nghiệm thu có **77 ca**. Kiểm tra tính toàn vẹn dùng SHA-256 ảnh trước và sau, kiểm tra mã băm của mô hình và luật, bắt lỗi khi xuất đè lên ảnh nguồn, và phát lại điểm cùng quyết định trên các manifest đã niêm phong. [Biên bản nghiệm thu](docs/FINAL_ACCEPTANCE_REPORT.md)

## Hạn chế

Metadata có thể bị sửa hoặc xóa. Nhiều can thiệp không tạo dấu hiệu có thể đọc được trong metadata. Isolation Forest có thể bỏ sót hoặc báo nhầm. Recall trên tập độc lập mới là 50%, còn ba ca hồi quy chỉ đo ba kịch bản cụ thể. SHA-256 kiểm tra các byte giữa hai lần đọc. Kết quả phục vụ sàng lọc và cần được đối chiếu với bằng chứng khác trước khi kết luận về nguồn gốc hoặc chỉnh sửa ảnh.

## Tài liệu tham khảo

- [VISION · LESC, Đại học Florence](https://lesc.dinfo.unifi.it/materials/datasets/)
- [ExifTool · Phil Harvey](https://github.com/exiftool/exiftool)
- [Isolation Forest · Liu, Ting và Zhou](https://doi.org/10.1109/ICDM.2008.17)
- [IsolationForest · Scikit-learn](https://scikit-learn.org/stable/modules/generated/sklearn.ensemble.IsolationForest.html)
- [SHA-256 · NIST FIPS 180-4](https://doi.org/10.6028/NIST.FIPS.180-4)
- [PySide6 · Qt for Python](https://doc.qt.io/qtforpython-6/)
