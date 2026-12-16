# CHƯƠNG 3 TRIỂN KHAI THỰC NGHIỆM VÀ ĐÁNH GIÁ KẾT QUẢ

Chương này đánh giá Forensic_LTKB V3.1-FP theo hai mục tiêu. Mục tiêu thứ nhất là kiểm chứng nội dung JPEG ổn định trong lần phân tích. Mục tiêu thứ hai là đo mức phát hiện dấu hiệu bất thường metadata trên dữ liệu độc lập. Hệ thống cảnh báo 10/20 ảnh can thiệp và báo nhầm 2/40 ảnh âm. Tính toàn vẹn đạt trên cả 60 ảnh độc lập và 7 ảnh minh họa. [EV-105, EV-113]

## 3.1 Môi trường và dữ liệu thực nghiệm

Bảng 3.1. Môi trường và cấu trúc dữ liệu [EV-101, EV-102, EV-103]

| Hạng mục | Thông số |
| --- | --- |
| Hệ điều hành | Microsoft Windows 11 Home Single Language · build 26300 |
| CPU và RAM | 13th Gen Intel(R) Core(TM) i5-13420H · 12 luồng · 15,68 GiB khả dụng theo Windows |
| Phần mềm | Python 3.14.3, ExifTool 13.68, PySide6 và scikit-learn theo danh sách phiên bản |
| Mã nguồn | e578294 · cấu hình V3.1-FP |
| VISION độc lập | 60 JPEG, 20 họ, 20 thiết bị |
| Nhãn gốc / can thiệp / xử lý hợp pháp | 20 / 20 / 20 |
| Đối chiếu phát triển | 155 Train và 137 Validation, giao định danh và SHA-256 rỗng |

VISION ghi nhận ảnh từ thiết bị di động phục vụ nghiên cứu nhận diện nguồn. Dữ liệu được phát hành theo CC BY-SA 4.0 bởi CSP Lab., Đại học Florence [1, 2]. Mỗi họ trong tập độc lập có một ảnh nguồn, một ảnh can thiệp và một ảnh xử lý hợp pháp. Ảnh nguồn và ảnh xử lý hợp pháp tạo 40 mẫu âm. Các bản can thiệp tạo 20 mẫu dương.

Đối chiếu trực tiếp manifest phát triển theo SHA-256, mã ảnh, mã cha và mã họ không thấy giao nhau với tập độc lập. Hồ sơ tuyển mẫu còn ghi nhận kiểm tra pHash và khoảng cách số thứ tự ảnh VISION. Lượt thực nghiệm này kiểm tra lại manifest và dấu băm chính xác. Kết quả sàng lọc pHash toàn kho được dẫn từ hồ sơ đã niêm phong. [EV-102, EV-103]

## 3.2 Triển khai thực nghiệm

### 3.2.1 Trích xuất metadata và kiểm chứng SHA-256

Quy trình kiểm định dạng JPEG, băm trước, đọc ExifTool, xây dựng và tiền xử lý đặc trưng, chấm Isolation Forest cùng luật, băm sau rồi tổng hợp và xuất kết quả. Bộ đọc ExifTool giữ nhóm và định danh bản sao của thẻ để phân biệt giá trị trùng tên [3]. Chương trình định danh nội dung tệp bằng SHA-256 [4].

Ảnh 01_tham_chieu.jpg có dung lượng 3,657,812 byte và kích thước 3264 × 2448 pixel. ExifTool đọc Make = LG Electronics, Model = LG-D290, DateTimeOriginal = 2017:03:21 16:29:37, CreateDate = 2017:03:21 16:29:37 và ModifyDate = Vắng. ExposureTime là 0.009708737864 s, FNumber là 2.4 và ISO là 100. Cặp tọa độ GPS vắng, còn trường độ cao là 0. Nhóm cấp cao thấy trong JSON gồm Composite, EXIF, ExifTool, File. Cảnh báo ExifTool “Invalid EXIF text encoding for UserComment” liên quan cách mã hóa UserComment. Ảnh được xếp âm trong quyết định tổng hợp. Trường thiếu được lưu và xử lý theo schema. Cảnh báo của bộ đọc được giữ như một dấu hiệu cần xem xét trong ngữ cảnh. [EV-104, EV-007]

Đối với 67 lượt, Get-FileHash của PowerShell được chạy trước và sau pipeline. Mọi dấu băm trùng với giá trị niêm phong theo từng tệp. Biên nhận giữ thời điểm và thời gian hai lượt băm. SHA-256 xác nhận nội dung byte được đọc ở hai thời điểm giống nhau. Việc kết luận lịch sử chỉnh sửa cần thêm chứng cứ về nguồn và ngữ cảnh. [EV-105, EV-008]

![Hình 3.1. Dữ liệu metadata trực tiếp từ giao diện xử lý [EV-006]](../screenshots/06_metadata_table.png)

### 3.2.2 Xây dựng và tiền xử lý 22 đặc trưng

Metadata gốc là bản ghi thẻ ExifTool. Đặc trưng được xây dựng lấy các cờ, quan hệ thời gian, thông số phơi sáng và độ lệch hồ sơ từ bản ghi đó. Vector cuối cùng chứa đúng 22 cột float64 theo thứ tự của schema. Các giá trị số thiếu hoặc không hữu hạn được điền bằng median Train của từng cột. Cờ hiện diện hoặc hợp lệ giữ giá trị do mã sinh. Q1 và Q3 trong bảng GUI mô tả phân bố Train của từng đặc trưng và tạo hàng rào đối chiếu Q1 − 1,5 × IQR đến Q3 + 1,5 × IQR. Schema cài đặt thực tế dùng đủ 22 cột số và không sinh cột chỉ báo thiếu bổ sung. [EV-106, EV-107]

Hồ sơ ưu tiên cặp hãng–mẫu khi có hồ sơ phù hợp. Từng trường dựa trên nhóm thiết bị chỉ khi có ít nhất năm quan sát ở trường đó. Với trường thiếu hỗ trợ hoặc danh tính thiết bị có mâu thuẫn Make/Model, pipeline chuyển về thống kê toàn cục. Độ lệch là ln(1 + |x − median|/s), với s = max(IQR, 1,4826 × MAD). IQR = Q3 − Q1 và MAD = median(|x − median(x)|). Khi s bằng 0, thang thay thế là max(0,05 × |median|, 10⁻⁶). Median của hồ sơ dùng để đo độ lệch còn median của schema dùng để điền giá trị trống. [EV-107]

Ví dụ trên ảnh tham chiếu, gps_altitude_valid được đưa vào mô hình với giá trị 1.0. Hồ sơ của cột cho median 1.0, Q1 1.0 và Q3 1.0. Bảng 22 cột và hai bộ giá trị trước, sau tiền xử lý được cung cấp trong Excel để tránh chia cắt các hàng dài trong chương. [EV-106]

### 3.2.3 Isolation Forest và luật metadata

Điểm IF bằng âm của score_samples() từ Isolation Forest [5]. Nhánh thống kê cảnh báo từ ngưỡng 0.5460054696191579 trở lên. Nhánh luật tạo cảnh báo khi thấy lỗi cấu trúc hoặc có dấu hiệu cùng bằng chứng củng cố. V3.1-FP kết hợp hai nhánh bằng OR. Những ghi nhận yếu như thiếu dữ liệu có thể làm giao diện yêu cầu kiểm tra bổ sung. Nhãn dự đoán trong thực nghiệm lấy cờ cảnh báo tổng hợp. Điểm IF thể hiện mức độ khác biệt trong không gian đặc trưng. [EV-112, EV-113]

Thời gian. DateTimeOriginal chuyển từ 2015:08:02 14:44:34 sang 2015:09:01 14:44:34. CreateDate và ModifyDate giữ 2015:08:02 14:44:34 và 2015:08:02 14:44:34. Hai khoảng cách từ giờ chụp cùng tăng 30 ngày, trong khi giờ tạo và sửa trùng nhau. Hai đặc trưng log tăng từ 0 lên 14,7679. Điểm IF giữ 0,4134. Luật time_inconsistent được củng cố bởi cả hai khoảng cách và phát cảnh báo. [EV-108, EV-012]

GPS. Độ lớn GPSAltitude tăng từ 204,187 m lên 25.000 m, với cặp tọa độ giữ nguyên và GPSAltitudeRef hợp lệ. Độ lệch hồ sơ toàn cục tăng từ 0,3263 lên 4,4621. Điểm IF tăng từ 0,5373 lên 0,5793. Luật gps_altitude_review được củng cố vì có cặp tọa độ và các kiểm tra cấu trúc không phát hiện lỗi. Độ cao hiếm hoặc GPS thiếu cần được đối chiếu theo ngữ cảnh. [EV-109, EV-013]

Thiết bị. Make chuyển từ LENOVO sang Canon. Model giữ Lenovo P70-A, LensModel vắng. Cờ device_model_make_conflict và device_profile_backoff đều chuyển từ 0 thành 1. Hồ sơ rơi về mức toàn cục. Điểm IF 0,4860 dưới ngưỡng. Luật device_pair_review được củng cố theo hồ sơ hãng của model và quyết định tổng hợp phát cảnh báo. [EV-110, EV-014]

Xử lý hợp pháp. Manifest ghi thao tác CAPTION. ImageDescription được thêm và ThumbnailOffset dịch chuyển do bố trí phần EXIF. Điểm IF vẫn 0,4378, không có cảnh báo luật và cờ tổng hợp là âm. Những thay đổi này minh họa rằng byte metadata có thể thay đổi khi thao tác hợp pháp. Căn cứ của nhãn là manifest và phép đối chiếu với ảnh cha. [EV-115, EV-015]

### 3.2.4 Phân tích hàng loạt và xuất báo cáo

Bảng 3.2. Bảy ảnh minh họa [EV-111]

| Trường hợp | Điểm IF | Luật ghi nhận | Đối chiếu |
| --- | --- | --- | --- |
| Tham chiếu | 0,4378 | Không có | Phân loại âm đúng |
| Thời gian | 0,4134 | time_inconsistent | Cảnh báo ảnh can thiệp |
| GPS | 0,5793 | gps_altitude_review | Cảnh báo ảnh can thiệp |
| Thiết bị | 0,4860 | device_pair_review | Cảnh báo ảnh can thiệp |
| Xử lý hợp pháp | 0,4378 | Không có | Phân loại âm đúng |
| False Positive | 0,5735 | Không có | Báo động giả |
| False Negative | 0,4378 | Không có | Bỏ sót |

GUI xử lý đủ 7 ảnh trong 1,387 s theo đồng hồ pipeline của lượt GUI. Lượt 60 ảnh trên GUI hiện đủ 60/60 trong 7,656 s. JSON xuất từ GUI có 7 bản ghi. PDF mở đủ 15 trang. Hai hàm xuất từ chối đường đích trỏ vào chính tệp JPEG trong phép thử dùng bản sao. Các ảnh demo phục vụ minh họa từng kiểu hành vi. Độ chính xác của nghiên cứu được tính từ tập 60 ảnh. [EV-111, EV-118, EV-119, EV-018, EV-022]

## 3.3 Đánh giá kết quả thực nghiệm

Bảng 3.3. Ma trận nhầm lẫn của V3.1-FP [EV-112, EV-113]

| Nhãn thực tế | Dự đoán âm | Dự đoán dương |
| --- | --- | --- |
| Âm | 38 (TN) | 2 (FP) |
| Dương | 10 (FN) | 10 (TP) |

Bảng 3.4. Chỉ số đo được và cách tính [EV-113]

| Chỉ số | Cách tính | Kết quả |
| --- | --- | --- |
| Precision | TP / (TP + FP) | 83,33% |
| Recall | TP / (TP + FN) | 50,00% |
| F1-score | 2TP / (2TP + FP + FN) | 62,50% |
| Accuracy | (TP + TN) / N | 80,00% |
| FPR | FP / (FP + TN) | 5,00% |
| Balanced Accuracy | [Recall + TN / (TN + FP)] / 2 | 72,50% |
| ROC-AUC | Diện tích dưới đường TPR theo FPR | 0,8856 |

Accuracy 80,00% đo tỷ lệ dự đoán đúng trên cả hai nhãn. Recall 50,00% đo tỷ lệ phát hiện và tương ứng với 10/20 ảnh can thiệp. Precision 83,33% là tỷ lệ ảnh can thiệp trong 12 ảnh cảnh báo. Đường ROC dùng thứ hạng kết hợp [6]. Chính sách đặt mẫu có quyết định luôn dương ở mức 1, luôn âm ở mức −1 và dùng điểm IF cho mẫu còn lại. Trong lượt này nhánh luật mạnh đẩy mẫu lên mức 1. AUC lấy diện tích dưới đường ROC từ thứ hạng đó.

![Hình 3.2. Điểm IF theo nhãn thực tế và ngưỡng đã niêm phong [EV-122]](../figures/02_score_by_label.png)

![Hình 3.3. ROC của thứ hạng kết hợp [EV-123]](../figures/03_combined_roc.png)

Bảng 3.5. Đóng góp của các thành phần trên cùng 60 ảnh [EV-113]

| Thành phần | TP | FP | Precision | Recall | FPR | AUC |
| --- | --- | --- | --- | --- | --- | --- |
| Isolation Forest | 3 | 2 | 60,00% | 15,00% | 5,00% | 0,7700 |
| Luật metadata | 8 | 0 | 100,00% | 40,00% | 0,00% | 0,7000 |
| V3.1-FP | 10 | 2 | 83,33% | 50,00% | 5,00% | 0,8856 |

Trong 20 mẫu dương, luật phát hiện 8 ảnh, IF phát hiện 3 ảnh và giao của hai nhánh có 1 ảnh. Cấu hình tổng hợp phát hiện 10 ảnh. Hai báo động giả đều đến từ nhánh IF. ROC-AUC của nhánh luật được tính với xếp hạng nhị phân 0/1, phản ánh một điểm vận hành và các điểm đầu mút. Giá trị này cần đọc cùng bản chất đầu ra nhị phân của luật. [EV-113]

Ở ảnh False Positive D30_I_nat_0012, điểm IF 0,5735 trên ngưỡng, trong khi luật không phát cảnh báo. Đây là nguyên nhân trực tiếp đã xác minh. Dữ liệu hiện có mô tả các đặc trưng và hồ sơ toàn cục nhưng không đủ để quy điểm vượt ngưỡng cho một cột duy nhất. [EV-116, EV-016]

Ở ảnh False Negative D04_I_nat_0021__V31FP_TIME, DateTimeOriginal chuyển từ 2017:03:21 16:29:37 sang 2017:04:20 16:29:37. time_capture_create tăng lên 14,7679. ModifyDate vắng, nên điều kiện củng cố gồm hai khoảng cách thời gian không đồng thời thỏa. Điểm IF giữ 0,4378 dưới ngưỡng và luật không cảnh báo. Tập độc lập ghi nhận thêm các dạng bỏ sót khác trong bảng phân nhóm. [EV-117, EV-017, EV-120]

Bảng 3.6. Các mốc xử lý đo trên 60 ảnh, đơn vị ms [EV-114]

| Mốc | Trung bình | Trung vị | Min | Max | SD mẫu |
| --- | --- | --- | --- | --- | --- |
| Kiểm tra JPEG | 46,51 | 45,07 | 2,78 | 97,38 | 20,93 |
| SHA-256 trước | 2,11 | 1,87 | 0,17 | 5,23 | 1,21 |
| ExifTool phân bổ | 37,40 | 35,06 | 32,28 | 45,12 | 4,64 |
| Tiền xử lý, luật và suy luận | 24,54 | 23,15 | 15,71 | 34,64 | 5,59 |
| SHA-256 sau | 2,31 | 2,14 | 0,17 | 6,15 | 1,16 |
| Tổng mốc phân bổ | 112,88 | 109,61 | 55,65 | 172,21 | 23,64 |

Thời gian tường của lượt pipeline trên 60 ảnh là 7,584 s, tương đương 7,91 JPEG/s. Đây là một lượt đo cục bộ, tối đa 16 ảnh mỗi lô, sau bước đọc tệp để đối chiếu Get-FileHash và trước khi xuất báo cáo. Thời gian ExifTool phân bổ bằng thời gian chạy lệnh của lô chia đều cho số ảnh trong lô. Tổng từng mốc trên mỗi ảnh và tổng thời gian tường bao phủ phạm vi đo khác nhau. SD dùng mẫu số n − 1 trên 60 giá trị của từng mốc. [EV-114]

![Hình 3.4. Phân bố thời gian các mốc xử lý theo ảnh [EV-125]](../figures/05_processing_time.png)

## 3.4 Nhận xét và hạn chế

Các kết quả cho thấy V3.1-FP hỗ trợ sàng lọc metadata bằng bằng chứng cấu trúc, quan hệ giữa trường và điểm theo hồ sơ Train. Giá trị thực nghiệm đi kèm giới hạn phát hiện. Một số thay đổi tồn tại trong thẻ nhưng rơi dưới ngưỡng và thiếu căn cứ để kích hoạt luật. Số lượng 20 họ ảnh giới hạn độ đại diện cho thiết bị và kiểu xử lý mới. Các bản dẫn xuất cùng một họ chia sẻ nguồn, vì vậy 60 dòng không tạo thành 60 họ độc lập.

Trong ứng dụng điều tra, cần dùng kết quả để ưu tiên ảnh và thẻ cần rà soát. SHA-256 có ý nghĩa trong khoảng thời gian kiểm tra. Anomaly score và luật cần đọc cùng lịch sử thu nhận, các tài liệu liên quan và nguồn đối chiếu khác. Hướng nghiên cứu tiếp theo có thể bổ sung các họ ảnh mới với thiết kế đánh giá đăng ký trước và đo khoảng tin cậy theo họ ảnh.

## Kết luận chương

Thực nghiệm phát lại giữ nguyên 10 TP, 38 TN, 2 FP và 10 FN. Hệ thống đạt Recall 50,00% và FPR 5,00% trên tập độc lập. Hai nhánh bổ trợ nhau và phép băm xác nhận nội dung các ảnh ổn định giữa hai lần kiểm tra. Phụ lục lưu từng dự đoán và hồ sơ để tái kiểm chứng.

## Tài liệu tham khảo

[1] Shullani, D. và cộng sự (2017). VISION: a video and image dataset for source identification. DOI 10.1186/s13635-017-0067-2. https://doi.org/10.1186/s13635-017-0067-2

[2] CSP Lab. (2017). VISION dataset và điều khoản CC BY-SA 4.0. https://lesc.dinfo.unifi.it/VISION/README.txt

[3] Harvey, P. ExifTool application documentation. https://exiftool.org/exiftool_pod.html

[4] NIST (2015). Secure Hash Standard, FIPS 180-4. https://doi.org/10.6028/NIST.FIPS.180-4

[5] Liu, F. T., Ting, K. M. và Zhou, Z.-H. (2008). Isolation Forest. DOI 10.1109/ICDM.2008.17. https://doi.org/10.1109/ICDM.2008.17

[6] Fawcett, T. (2006). An introduction to ROC analysis. DOI 10.1016/j.patrec.2005.10.010. https://doi.org/10.1016/j.patrec.2005.10.010
