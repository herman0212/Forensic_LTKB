# Đặc trưng đầu vào thực tế

Các cột được đọc từ bộ tiền xử lý trong mô hình đã niêm phong. Thứ tự dưới đây là thứ tự đưa vào Isolation Forest.

## IF-V2 · 10 cột

1. `exposure_iso_normalized`
2. `exposure_iso_normalized__missing`
3. `exposure_value`
4. `exposure_value__missing`
5. `iso`
6. `f_number`
7. `f_number__missing`
8. `exposure_time`
9. `gps_altitude`
10. `gps_altitude__missing`

## V3.1-FP · 22 cột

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

Các cột thời gian, GPS, thiết bị, thông số phơi sáng và độ lệch hồ sơ phục vụ đánh giá. Dữ liệu thiếu được xử lý bằng schema đã niêm phong. Luật V3.1-FP chạy song song với điểm thống kê.

[Chính sách đã niêm phong](../config/fp_policy.json)
