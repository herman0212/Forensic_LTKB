# Can thiệp metadata và đối chứng hợp pháp

Mục tiêu là 100 ảnh cho mỗi kịch bản, gồm 50 Validation và 50 Test. Mức dễ, trung bình, khó luân phiên trong các ca xác minh thành công. Seed 2017, mã nguồn và tên biến thể tạo lựa chọn tái lập. Mỗi ảnh nguồn góp tối đa một ảnh cho mỗi kịch bản trong một phân vùng. Giá trị được chọn theo mã ảnh và metadata nguồn.

| Kịch bản | Dễ | Trung bình | Khó |
|---|---|---|---|
| M01 | Dịch giờ chụp nhiều tháng hoặc năm. | Dịch giờ chụp một số giờ với phút thay đổi. | Dịch đồng bộ các thời điểm EXIF một số giây. |
| M02 | Đổi tọa độ và độ cao. | Dịch tọa độ nhiều hơn mức khó khi có cặp tọa độ gốc. | Dịch tọa độ nhỏ khi có cặp gốc hợp lệ. |
| M03 | Thay mẫu và khai báo ống kính dễ tạo bất nhất. | Thay một trường tên mẫu. | Đổi cặp hãng và mẫu sang cặp có thật. |
| M04 | Thay ISO và khẩu độ sang giá trị cực đoan đối với nhóm máy. | Thay thời gian phơi sáng và bù sáng. | Chọn ISO trong dải thường gặp, khác giá trị nguồn. |
| M05 | Xóa các nhóm tag được ExifTool cho phép xóa. | Xóa một số tag có sẵn hoặc nhóm EXIF nếu phù hợp. | Xóa một tag tùy chọn hiện hữu. |
| M06 | Kết hợp thay đổi thời gian, GPS và thông số phơi sáng. | Kết hợp các lựa chọn mức trung bình. | Kết hợp các thay đổi nhỏ hoặc hợp lý ở từng nhóm. |

Nếu ảnh nguồn thiếu tọa độ dùng được, M02 và M06 có thể thêm một cặp tọa độ đối chứng. Khi đó mức khó nghĩa là giá trị nhập hợp lệ về hình thức, vì ảnh nguồn thiếu giá trị để đối chiếu độ dịch chuyển. Nhãn ghi lịch sử can thiệp và mức độ thiết kế. Giá trị hợp lệ hoặc thao tác xóa văn bản cũng có thể xuất hiện trong quy trình hợp pháp, do đó cần kiểm tra nguy cơ báo động giả.

Mỗi lần tạo xác minh SHA-256 nguồn, tạo bản sao, gọi ExifTool ở chế độ ghi trên bản sao, trích xuất lại bằng ExifTool và kiểm tra giá trị hoặc tag bị xóa theo yêu cầu. M06 cần có thay đổi quan sát được trong cả ba nhóm. Ghi danh sách tag có thay đổi thực tế, giá trị trước/sau, cảnh báo, hash nguồn và hash bản dẫn xuất. Các trường suy diễn, trạng thái ExifTool và thời gian tệp được loại khỏi phép so tag nhúng. Giữ ngữ cảnh nhiều hãng, nguồn và giá trị để giảm nguy cơ học một dấu vết duy nhất của ExifTool. Cần đánh giá thêm ảnh đối chứng tạo từ công cụ khác trước khi khẳng định tính khái quát của phương pháp.

## Đối chứng hợp pháp

Mỗi tập đánh giá có mục tiêu 25 ảnh cho mỗi quy trình, gồm 25 bản VISION social có mã ghép native, 25 bản chỉnh độ tương phản và xuất JPEG, 25 bản đổi kích thước và xuất JPEG, 25 bản xóa GPS có thật trong ảnh nguồn. Các bản VISION social được chọn theo cùng mã thiết bị và số ảnh từ thư mục FBH, FBL hoặc WA theo phương pháp đối sánh VISION công bố. Nhật ký giữ URL bản native và URL bản social. Đối chứng xuất và resize dùng Pillow để tạo ảnh. Việc trích xuất và kiểm tra metadata luôn dùng ExifTool. Bản xuất JPEG do script là đối chứng thao tác thông thường, với biến thể phần mềm thương mại hoặc ứng dụng di động có thể bổ sung khi có dữ liệu truy nguyên.

[Nhật ký xác minh thực tế](../outputs/stage2/milestone_b/manipulation_verification.json) · [Kết quả nghiệm thu](../outputs/stage2/milestone_b/stage2_final_report.md) · [Quy ước VISION](https://link.springer.com/article/10.1186/s13635-017-0067-2)

