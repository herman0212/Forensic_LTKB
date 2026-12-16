# Forensic_LTKB – Image Metadata Forensics

## Giới thiệu

Forensic_LTKB hỗ trợ điều tra số trên ảnh JPEG. Ứng dụng đọc metadata hiện có, đối chiếu SHA-256 của tệp trước và sau phân tích, và sàng lọc dấu hiệu bất thường. Demo sử dụng V3.1-FP, kết hợp điểm Isolation Forest với luật metadata trong một quy trình thống nhất.

## Chức năng chính

- Chọn một hoặc nhiều JPEG, kiểm tra định dạng và đối chiếu SHA-256 trước và sau phân tích.
- Xem thiết bị, thời gian, GPS, các nhóm EXIF, XMP, IPTC và các nhóm mà ExifTool thực tế đọc được.
- Xem điểm thống kê, ngưỡng, các cột đầu vào, dấu hiệu từ luật và kết luận sàng lọc.
- Xem ma trận nhầm lẫn và chỉ số kiểm thử độc lập. Xuất báo cáo phân tích JSON hoặc PDF.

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

Chọn ảnh → kiểm tra định dạng JPEG → SHA-256 trước phân tích → ExifTool đọc metadata → trích xuất và tiền xử lý đặc trưng → chấm điểm Isolation Forest và áp dụng luật metadata → SHA-256 sau phân tích → kết luận và xuất JSON/PDF. Chương trình ghi lỗi theo từng ảnh và vẫn thử đọc SHA-256 lần cuối khi bước trích xuất hoặc chấm điểm gặp lỗi.

## Phương pháp nghiên cứu

Isolation Forest được huấn luyện trên ảnh gốc thuộc tập Train. Điểm bất thường bằng `-score_samples`, với giá trị lớn hơn biểu thị metadata khác biệt hơn trong không gian đặc trưng. Độ lệch theo hồ sơ tham chiếu dùng thống kê của cặp hãng–mẫu nếu trường tương ứng đủ dữ liệu. Hệ thống dùng hồ sơ toàn cục khi thiếu dữ liệu phù hợp hoặc khi danh tính thiết bị khai báo mâu thuẫn.

V3.1-FP hiển thị riêng điểm Isolation Forest và bằng chứng từ luật. Chính sách phân cấp được chọn trên Validation phát cảnh báo khi có lỗi cấu trúc metadata, dấu hiệu được củng cố bởi luật hoặc điểm Isolation Forest **lớn hơn hoặc bằng 0,5460054696191579**. Dữ liệu thiếu, giá trị hiếm và dấu vết xử lý được phân loại để người dùng đối chiếu theo ngữ cảnh. [Danh sách cột thực nhận](docs/FEATURES.md) · [Cấu hình V3.1-FP](config/fp_policy.json)

### 22 cột đưa vào mô hình

1. `gps_altitude_valid`
2. `has_coordinates`
3. `exposure_iso_normalized`
4. `exposure_value`
5. `orientation_valid`
6. `time_capture_create`
7. `time_capture_modify`
8. `time_create_modify`
9. `time_invalid_count`
10. `gps_coordinates_invalid`
11. `gps_incomplete`
12. `gps_altitude_invalid`
13. `gps_signed_altitude_log`
14. `device_model_make_conflict`
15. `device_profile_backoff`
16. `v31_profile_aspect_ratio`
17. `v31_profile_iso`
18. `v31_profile_exposure_time`
19. `v31_profile_f_number`
20. `v31_profile_focal_length`
21. `v31_profile_gps_altitude`
22. `v31_profile_exposure_iso_normalized`

## Bộ dữ liệu

Nghiên cứu dùng JPEG VISION của Shullani, Fontani, Iuliani, Al Shaya và Piva. Tập kiểm thử độc lập của V3.1-FP gồm **60 JPEG từ 20 họ mới**. Mỗi họ có một ảnh nguồn, một bản can thiệp và một bản xử lý hợp pháp. Bốn thao tác hợp pháp là thêm chú thích, ghi lại thông tin phần mềm, xuất lại JPEG và xóa GPS vì quyền riêng tư.

Ảnh cùng nguồn và ảnh dẫn xuất đi cùng một phân vùng. SHA-256, mã nguồn ảnh, quan hệ cha–con và pHash được dùng để kiểm tra chồng lấn. pHash chỉ phục vụ kiểm toán dataset. 

## Kết quả thực nghiệm

Kết quả V3.1-FP kết hợp trên **60 JPEG thuộc 20 họ ảnh VISION độc lập**.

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

| | Dự đoán tham chiếu | Dự đoán can thiệp |
| --- | ---: | ---: |
| Thực tế tham chiếu | 38 (TN) | 2 (FP) |
| Thực tế can thiệp | 10 (FN) | 10 (TP) |

ROC-AUC 0,8856 được tính trên thứ hạng kết hợp. Luật đưa các trường hợp có quyết định cố định lên đầu hoặc xuống cuối thứ hạng, còn các trường hợp phụ thuộc mô hình được xếp theo điểm Isolation Forest. [Phương pháp thực nghiệm](docs/EXPERIMENTS.md) · [Chỉ số đã niêm phong](config/experiments.json)

## Hồ sơ thực nghiệm

Hồ sơ V3.1-FP gồm Chương 3, bảng kết quả từng ảnh, ảnh chụp giao diện và biên nhận phát lại 60 JPEG. Gói có metadata VISION, gồm tọa độ GPS khi ảnh ghi nhận trường này.

[Báo cáo nghiệm thu](outputs/research_evidence/FINAL_EXPERIMENT_REPORT.md) · [Danh mục minh chứng](outputs/research_evidence/EVIDENCE_INDEX.md) · [Chương 3 PDF](outputs/research_evidence/report/Chuong_3_Thuc_nghiem.pdf) · [Manifest SHA-256](outputs/research_evidence/manifest_sha256.json)

## Cấu trúc thư mục

~~~text
Forensic_LTKB/
├── main.py               Điều phối GUI, CLI và báo cáo
├── core/                 SHA-256, ExifTool và Isolation Forest
├── gui/                  Giao diện PySide6
├── forensic_support/     Adapter và các hàm hỗ trợ dùng lại
├── config/               Chính sách đã khóa và bảng số liệu tổng hợp
├── scripts/              Phát lại kết quả đã niêm phong
├── tests/                Kiểm thử và JPEG mẫu
├── docs/                 Tài liệu trình diễn, kiến trúc và nghiệm thu
├── tools/exiftool/       ExifTool và tài liệu cài
├── models/               Mô hình cục bộ, cấp qua gói chạy riêng
├── dataset/independent/  60 JPEG và minh chứng, lưu trong bản bàn giao cục bộ
├── demo_samples/         Ảnh trình diễn cục bộ
├── outputs/              Báo cáo và minh chứng cục bộ
└── requirements.txt, pytest.ini, setup.bat, run.bat, .gitignore
~~~

## Cài đặt trên Windows x64

1. Cài Python 3.14 x64, bật Python Launcher hoặc thêm Python vào PATH. Đăng nhập GitHub bằng tài khoản có quyền đọc kho riêng tư.
2. Clone mã nguồn.

   ~~~powershell
   git clone https://github.com/herman0212/Forensic_LTKB.git
   cd Forensic_LTKB
   ~~~

3. Lấy `Forensic_LTKB-V3.1-FP-model.zip` từ bộ bàn giao cục bộ trong `outputs/final_demo/`. Bản clone cung cấp mã nguồn và ảnh kiểm thử nhỏ. Gói mô hình, bộ ảnh trình diễn và dữ liệu nghiên cứu được cung cấp riêng. Chép ZIP vào thư mục gốc của bản clone và chạy lệnh sau. Sau khi giải nén, Joblib nằm tại `models/v3_1/IF-V3.1.joblib`.

   ~~~powershell
   $modelZip = '.\Forensic_LTKB-V3.1-FP-model.zip'
   $expected = '4c3db1d1443c20dc4c346a8dd6ff30b1ec5a03ee6b9cd6e8939eb7d1a70e18c4'
   if ((Get-FileHash -LiteralPath $modelZip -Algorithm SHA256).Hash -ne $expected) {
       throw 'SHA-256 của gói mô hình không khớp.'
   }
   Expand-Archive -LiteralPath $modelZip -DestinationPath .
   ~~~

4. Đặt ExifTool Windows x64 13.68 vào `tools/exiftool/`, gồm `exiftool.exe` và thư mục `exiftool_files/` ở cạnh nhau. Chương trình ưu tiên bản trong dự án rồi mới tìm ExifTool trên `PATH`. [Hướng dẫn tải, giải nén và kiểm tra SHA-256 của ExifTool](tools/exiftool/README.md)
5. Chạy `setup.bat` để tạo `.venv`, cài phụ thuộc và kiểm tra mô hình. Lệnh `run.bat --check` của cấu hình nghiệm thu in `ExifTool 13.68 · V3.1-FP`. Chạy `run.bat` để mở giao diện.

~~~powershell
.\setup.bat
.\run.bat --check
.\run.bat
~~~

## Sử dụng

1. Chọn một hoặc nhiều JPEG.
2. Chọn **Phân tích**. Xem thông tin thiết bị, thời gian và GPS ở **Tổng quan**.
3. Dùng **Metadata** để lọc theo nhóm hoặc xem JSON gốc. Xem SHA-256 trong **Tính toàn vẹn**.
4. Mở **Dấu hiệu bất thường** để xem điểm, ngưỡng, đặc trưng và luật. Kết luận là **Không phát hiện dấu hiệu bất thường**, **Phát hiện dấu hiệu bất thường**, hoặc **Cần kiểm tra bổ sung**.
5. Dùng **Xuất JSON** hoặc **Xuất PDF**. Báo cáo xuất từ ảnh có GPS có thể chứa tọa độ.

~~~powershell
.\run.bat .\tests\fixtures\minimal.jpg --json .\outputs\demo.json --pdf .\outputs\demo.pdf
~~~

![Tab Thực nghiệm trong giao diện Forensic_LTKB](docs/demo.png)

[Hướng dẫn trình diễn](docs/DEMO_GUIDE.md)

## Kiểm thử

~~~powershell
.\.venv\Scripts\python.exe -m pytest -ra -p no:cacheprovider
~~~

Bộ kiểm thử vận hành đạt **37/37** trên bản nghiệm thu và bản cài sạch Windows x64 với Python 3.14.3. Lệnh phát lại thực nghiệm chạy riêng từ kho nghiên cứu. Phát lại đã đối chiếu từng nhãn, điểm, quyết định và SHA-256 trên 60 ảnh thuộc 20 họ VISION độc lập. [Hướng dẫn phát lại](docs/REPRODUCIBILITY.md) · [Biên bản nghiệm thu](docs/FINAL_ACCEPTANCE_REPORT.md)

## Hạn chế

Metadata có thể bị sửa hoặc xóa. Nhiều can thiệp không tạo dấu hiệu có thể đọc được trong metadata. Isolation Forest có thể bỏ sót hoặc báo nhầm. Tập độc lập có Recall 50% với 10/20 ảnh can thiệp bị bỏ sót. SHA-256 khớp xác nhận các byte được đọc trước và sau phân tích giống nhau. Để kết luận về nguồn gốc hoặc việc chỉnh sửa ảnh, cần đối chiếu cảnh báo metadata với bằng chứng khác.

## Tài liệu tham khảo

- [VISION · LESC, Đại học Florence](https://lesc.dinfo.unifi.it/materials/datasets/)
- [ExifTool · Phil Harvey](https://github.com/exiftool/exiftool)
- [Isolation Forest · Liu, Ting và Zhou](https://doi.org/10.1109/ICDM.2008.17)
- [IsolationForest · Scikit-learn](https://scikit-learn.org/stable/modules/generated/sklearn.ensemble.IsolationForest.html)
- [SHA-256 · NIST FIPS 180-4](https://doi.org/10.6028/NIST.FIPS.180-4)
- [PySide6 · Qt for Python](https://doc.qt.io/qtforpython-6/)
