# Nghiệm thu thực nghiệm Forensic_LTKB

**Trạng thái PASS cho các thực nghiệm TN01–TN13 và đối chiếu kết quả.** Commit sử dụng là `e5782941c83431c9116cc38a3b17e70384ea17fc`. Toàn bộ pipeline sử dụng V3.1-FP và ngưỡng `0.5460054696191579`. Git vẫn sạch, minh chứng lưu cục bộ.

| Hạng mục | Kết quả |
| --- | --- |
| Môi trường và pytest | Windows 11, Python 3.14.3, ExifTool 13.68. 37/37 đạt trước và sau. pip check đạt |
| Tập chính thức | 60 JPEG, 20 họ, mỗi họ 3 ảnh. 40 âm và 20 dương. Giao định danh và SHA-256 với hồ sơ Train/Validation rỗng |
| Tính toàn vẹn | 60 ảnh độc lập và 7 ảnh demo khớp SHA-256 niêm phong, băm hai lần bằng pipeline và Get-FileHash |
| Phát lại | 60/60 khớp nhãn, điểm, quyết định và SHA-256. JSON phát lại trùng byte với biên nhận trước |
| GUI và xuất | Năm tab, lô 7 và 60 ảnh đều hoàn tất. JSON đủ 7 bản ghi, PDF phân tích mở đủ 15 trang |
| Hiệu năng | 7,584 s cho 60 ảnh, 7,91 JPEG/s trong lượt đo cục bộ |
| Gói bàn giao | 91 tệp minh chứng có mã, 25 ảnh chụp thật, 18 bảng CSV và 5 biểu đồ, mỗi biểu đồ có PNG 300 DPI và SVG |

## Kết quả dự đoán độc lập

| TP | TN | FP | FN | Precision | Recall | F1 | Accuracy | FPR | Balanced Accuracy | ROC-AUC |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 10 | 38 | 2 | 10 | 83,33% | 50,00% | 62,50% | 80,00% | 5,00% | 72,50% | 0,8856 |

## Thực nghiệm và phát hiện chính

- TN01–TN03 đọc metadata ảnh tham chiếu, đối chiếu 67 SHA-256 và xuất bộ giá trị trước, sau tiền xử lý cho 22 đặc trưng. [Metadata](03_metadata/reference_analysis.json) · [SHA-256](tables/sha256_67.csv) · [Từ điển](tables/feature_dictionary_22.csv)
- TN04–TN08 đối chiếu ảnh thời gian, GPS, thiết bị, xử lý hợp pháp và hai ca sai. Luật phát hiện ca thời gian và thiết bị dù điểm IF dưới ngưỡng. Ca bỏ sót chỉ dịch mốc chụp và không có ModifyDate để đáp ứng điều kiện củng cố. [Các trường đã đổi](tables/paired_metadata_changes.csv) · [Các trường hợp FP/FN](tables/fp_fn.csv)
- TN09 và TN13 dùng nút xuất trên GUI thật. Hai hàm xuất từ chối đích trùng JPEG trong phép thử trên bản sao. [Bằng chứng GUI](14_export_reports/gui_verification.json) · [Kiểm tra bảo vệ tệp](14_export_reports/source_protection.json)
- TN10–TN11 đo trên cùng 60 ảnh. Isolation Forest phát hiện 3/20 ảnh can thiệp, luật phát hiện 8/20 và kết hợp phát hiện 10/20. Cả hai báo động giả đến từ nhánh Isolation Forest. AUC của luật dùng thứ hạng nhị phân. [Số liệu thành phần](tables/component_metrics.csv) · [Dự đoán](12_independent_evaluation/predictions_60.json)
- TN12 đo một lượt pipeline với lô tối đa 16 ảnh, sau bước đọc tệp để kiểm chứng bằng PowerShell. ExifTool báo theo thời gian lô phân bổ bình quân cho từng JPEG. [Hiệu năng](13_performance/performance.json)

## Giới hạn và kiểm tra tài liệu

Recall 50,00% tương ứng bỏ sót 10 trên 20 ảnh can thiệp. Tập 20 họ giới hạn tính đại diện. Dấu hiệu metadata và điểm Isolation Forest hỗ trợ sàng lọc. SHA-256 trùng xác nhận nội dung quan sát được giữa các lượt băm, không xác định lịch sử chỉnh sửa. pHash toàn kho được đối chiếu theo hồ sơ tuyển mẫu đã niêm phong, còn giao định danh và SHA-256 với manifest phát triển được kiểm tra lại trong lượt này.

Tệp Word đã được kiểm tra cấu trúc A4, Times New Roman, giãn dòng và 4 hình nhúng. PDF chương 8 trang được kết xuất từ chính văn bản, bảng và hình nhúng trong DOCX với dàn trang độc lập do Word không hoàn tất xuất trực tiếp. Văn bản PDF, công thức, bảng và toàn bộ trang đã được đối chiếu. Hai PDF đều được mở và kiểm tra hiển thị. [Biên nhận kiểm tra tài liệu](14_export_reports/document_structure_qa.json)

## Bàn giao

- [Chương 3 Word](report/Chuong_3_Thuc_nghiem.docx) · [PDF](report/Chuong_3_Thuc_nghiem.pdf) · [Markdown](report/Chuong_3_Thuc_nghiem.md)
- [Phụ lục 60 ảnh](report/Phu_luc_Ket_qua_60_anh.xlsx) · [Bảng tổng hợp](report/Bang_tong_hop_ket_qua.xlsx)
- [Danh mục minh chứng Markdown](EVIDENCE_INDEX.md) · [Danh mục Excel](EVIDENCE_INDEX.xlsx) · [Manifest SHA-256](manifest_sha256.json)
- [Tài liệu tham khảo BibTeX](report/Tai_lieu_tham_khao.bib) · [Hướng dẫn sử dụng minh chứng](report/Huong_dan_su_dung_minh_chung.md)
