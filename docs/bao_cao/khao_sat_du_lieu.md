# Khảo sát dữ liệu

> Phần báo cáo "Khảo sát dữ liệu". Số liệu đo ngày 04/12/2026 trên kho DuckDB đã nạp đủ 24 tháng (`raw.yellow_tripdata`: 89.892.322 dòng), bằng truy vấn chỉ đọc. Truy vấn gốc nằm trong `sql/profiling/`; quy tắc cờ chất lượng nằm trong `dbt/models/staging/stg_yellow_taxi_trips.sql` (xem thêm `docs/guides/staging.md`).

## 1. Các nguồn dữ liệu

| Nguồn | Định dạng | Nơi lấy | Phạm vi dùng | Kích thước | Bảng đích |
|---|---|---|---|---|---|
| **Yellow Taxi Trip Records** | Parquet, mỗi tháng một file `yellow_tripdata_YYYY-MM.parquet` | NYC Taxi & Limousine Commission (TLC), `https://d37ci6vzurychx.cloudfront.net/trip-data/` | 24 file, 2024-01 → 2025-12 | khoảng 1,5 GB; 2,96 – 4,59 triệu dòng/tháng | `raw.yellow_tripdata` |
| **Taxi Zone Lookup** | CSV | TLC, `data/reference/taxi_zone_lookup.csv` | Toàn bộ | 265 khu vực | `raw.taxi_zone_lookup` |
| **Taxi Zone (ranh giới)** | Shapefile (`data/reference/taxi_zones.zip`) | TLC | Chỉ dùng vẽ bản đồ Power BI (đổi sang `powerbi/map_shapes/taxi_zones.topojson`) | 263 vùng | Không nạp vào kho |

### 1.1. Yellow Taxi Trip Records

Mỗi dòng là một chuyến taxi vàng do thiết bị trên xe (TPEP) ghi nhận. File có 19 cột nghiệp vụ; từ tháng 01/2025 có thêm cột thứ 20 `cbd_congestion_fee` (phí vào vùng thu phí ùn tắc Manhattan).

| Nhóm | Cột (tên trong kho) | Ghi chú |
|---|---|---|
| Nhà cung cấp | `vendor_id` | 1 Creative Mobile Technologies, 2 Curb Mobility, 6 Myle Technologies, 7 Helix (từ điển TLC 2025; bản cũ chỉ có 1, 2) |
| Thời gian | `tpep_pickup_datetime`, `tpep_dropoff_datetime` | Giờ đón, giờ trả |
| Hành khách, quãng đường | `passenger_count`, `trip_distance` (dặm) | `passenger_count` do tài xế nhập |
| Khu vực | `pu_location_id`, `do_location_id` | Mã Taxi Zone 1–265 |
| Phân loại | `ratecode_id`, `payment_type`, `store_and_fwd_flag` | |
| Tiền (USD) | `fare_amount`, `extra`, `mta_tax`, `tip_amount`, `tolls_amount`, `improvement_surcharge`, `congestion_surcharge`, `airport_fee`, `cbd_congestion_fee`, `total_amount` | `tip_amount` chỉ ghi nhận khi trả bằng thẻ |

Khi nạp, pipeline thêm 4 cột kiểm toán: `source_file_name`, `source_row_number` (thứ tự dòng trong file, từ 1), `batch_id`, `load_datetime` (xem mục Metadata).

**Số dòng theo tháng** (raw → giữ lại trong Fact):

| Tháng | Dòng raw | Dòng vào Fact | % bị loại | | Tháng | Dòng raw | Dòng vào Fact | % bị loại |
|---|---:|---:|---:|---|---|---:|---:|---:|
| 2024-01 | 2.964.624 | 2.926.176 | 1,30 | | 2025-01 | 3.475.226 | 3.328.747 | 4,21 |
| 2024-02 | 3.007.526 | 2.965.988 | 1,38 | | 2025-02 | 3.577.543 | 3.389.346 | 5,26 |
| 2024-03 | 3.582.628 | 3.522.898 | 1,67 | | 2025-03 | 4.145.257 | 3.913.851 | 5,58 |
| 2024-04 | 3.514.289 | 3.455.468 | 1,67 | | 2025-04 | 3.970.553 | 3.748.777 | 5,59 |
| 2024-05 | 3.723.833 | 3.662.543 | 1,65 | | 2025-05 | 4.591.845 | 4.201.784 | 8,49 |
| 2024-06 | 3.539.193 | 3.476.136 | 1,78 | | 2025-06 | 4.322.960 | 3.978.334 | 7,97 |
| 2024-07 | 3.076.903 | 3.016.993 | 1,95 | | 2025-07 | 3.898.963 | 3.595.533 | 7,78 |
| 2024-08 | 2.979.183 | 2.919.716 | 2,00 | | 2025-08 | 3.574.091 | 3.264.830 | 8,65 |
| 2024-09 | 3.633.030 | 3.558.445 | 2,05 | | 2025-09 | 4.251.015 | 3.940.747 | 7,30 |
| 2024-10 | 3.833.771 | 3.757.085 | 2,00 | | 2025-10 | 4.428.699 | 4.039.027 | 8,80 |
| 2024-11 | 3.646.369 | 3.572.752 | 2,02 | | 2025-11 | 4.181.444 | 3.723.841 | 10,94 |
| 2024-12 | 3.668.371 | 3.588.131 | 2,19 | | 2025-12 | 4.305.006 | 4.198.098 | 2,48 |
| **2024** | **41.169.720** | **40.422.331** | **1,82** | | **2025** | **48.722.602** | **45.322.915** | **6,98** |

Tổng: **89.892.322** dòng raw, **85.745.246** dòng vào Fact (95,39%), **4.147.076** dòng bị loại (4,61%). Tỷ lệ loại năm 2025 cao hơn hẳn 2024, chủ yếu do số chuyến tiền âm ở Flex Fare (`payment_type = 0`) tăng: khoảng 2,05 triệu dòng năm 2025 so với 127 nghìn dòng năm 2024 (xem mục 2).

**Phân bố các cột phân loại:**

| Cột | Giá trị (số dòng, tỷ lệ) |
|---|---|
| `vendor_id` | 1: 19.302.791 (21,47%) · 2: 70.027.349 (77,90%) · 6: 26.051 (0,03%) · 7: 536.131 (0,60%) |
| `payment_type` | 0 Flex Fare: 15.703.126 (17,47%) · 1 thẻ: 61.506.159 (68,42%) · 2 tiền mặt: 10.194.433 (11,34%) · 3 không thu: 599.890 (0,67%) · 4 tranh chấp: 1.888.707 (2,10%) · 5 không rõ: 7 |
| `ratecode_id` | 1 chuẩn: 68.944.012 · 2 JFK: 2.704.804 · 3 Newark: 280.643 · 4 Nassau/Westchester: 217.870 · 5 thỏa thuận: 770.369 · 6 đi chung: 127 · 99 không rõ: 1.271.371 · NULL: 15.703.126 |
| `passenger_count` | 0: 661.416 · 1: 58.046.103 · 2: 10.537.399 · 3–6: 4.943.848 · 7–9: 430 · NULL: 15.703.126 |

**Khoảng giá trị:** giờ đón từ 2002-12-31 đến 2026-06-26 (ngoài phạm vi file, xem dị thường #1); `trip_distance` từ 0 đến 398.608,62 dặm (trung vị 1,80); `fare_amount` từ −2.261,20 đến 863.372,12 USD; `total_amount` từ −2.265,45 đến 863.380,37 USD (trung vị 21,06).

**Cột NULL:** `passenger_count`, `ratecode_id`, `store_and_fwd_flag`, `congestion_surcharge`, `airport_fee` cùng NULL ở đúng 15.703.126 dòng, trùng khớp tập `payment_type = 0` (Flex Fare). `cbd_congestion_fee` NULL ở 41.169.720 dòng, gần như toàn bộ là năm 2024 (cột chưa tồn tại). Các cột thời gian, mã khu vực, tiền, quãng đường, `vendor_id`, `payment_type` không có NULL.

### 1.2. Taxi Zone Lookup

265 dòng, khóa `location_id` duy nhất, không NULL. Các cột: `borough`, `zone`, `service_zone`.

| Borough | Số khu vực |
|---|---:|
| Queens | 69 |
| Manhattan | 69 |
| Brooklyn | 61 |
| Bronx | 43 |
| Staten Island | 20 |
| EWR (sân bay Newark) | 1 |
| Unknown (mã 264) | 1 |
| N/A (mã 265, "Outside of NYC") | 1 |

Điểm cần lưu ý: mã 264 (Unknown) và 265 (Outside of NYC) không phải khu vực thật nên không có hình trên bản đồ. Có tên zone trùng nhau: "Corona" (56, 57) và "Governor's Island/Ellis Island/Liberty Island" (103, 104, 105), nên xếp hạng tuyến phải theo mã, không theo tên. Nguồn không có ngày hiệu lực, nên lịch sử thay đổi khu vực được theo dõi bằng snapshot SCD Type 2 (`DimLocation`).

## 2. Dị thường và cách xử lý

Nguyên tắc: **staging không xóa dòng nào**. Mỗi loại dị thường thành một cờ `is_*` (luôn true/false) và được khai báo thành một Rule (`DQ01`–`DQ14`) trong bảng `dq.dq_rules`; số dòng vi phạm theo Rule và theo tháng có trong bảng `dq.dq_rule_violations`. Tầng DDS chỉ giữ dòng có `is_valid_for_fact = true`. Các dị thường còn lại vẫn giữ trong Fact, xử lý bằng cách gán thành viên Unknown hoặc loại khỏi phép tính trung bình liên quan.

### 2.1. Dị thường bị loại khỏi Fact

Điều kiện giữ dòng (`is_valid_for_fact`): giờ trả **sau** giờ đón, giờ đón trong `[2024-01-01, 2026-01-01)`, `fare_amount`, `total_amount`, `trip_distance` không âm và không NULL. Mỗi điều kiện là một Rule `EXCLUDE_FROM_FACT` có cờ riêng (#19), nên mọi dòng bị loại đều biết lý do.

| # | Dị thường | Quy tắc (cờ staging) | Số dòng vi phạm | Số dòng bị loại thật* | Lý do loại |
|---|---|---|---:|---:|---|
| 1 | Giờ đón ngoài kỳ 2024–2025 | `is_pickup_out_of_period` | 59 | **59** | Lỗi đồng hồ thiết bị (năm 2002, 2007–2009, 2023, 2026); không thuộc kỳ phân tích |
| 2 | Giờ trả trước giờ đón | `is_dropoff_before_pickup` | 3.810 | **3.810** | Thời lượng âm, không tính được vận tốc, thời gian |
| 3 | Giờ trả bằng giờ đón (thời lượng 0) | `is_zero_duration` | 556.004 | **556.004** | Chuyến không có thật hoặc bị hủy; thời lượng 0 làm vận tốc vô hạn. 536.131 dòng (96%) là **toàn bộ** chuyến của vendor 7 (Helix, xuất hiện từ 12/2024): hãng này ghi giờ trả trùng giờ đón |
| 4 | Tiền âm (`fare` hoặc `total` < 0) | `is_negative_amount` | 3.587.479 | **3.587.203** | Giao dịch hoàn tiền, điều chỉnh, không phải doanh thu chuyến đi. 100% thuộc vendor 2; năm 2025 tập trung ở Flex Fare (2,05 triệu dòng) |
| 5 | Quãng đường âm | `is_distance_negative` (DQ16) | 0 | 0 | Không gặp trong 24 tháng; quy tắc vẫn giữ để chặn |
| 5b | Thiếu giá trị bắt buộc (giờ đón, giờ trả, `fare`, `total`, quãng đường NULL) | `is_required_value_missing` (DQ15) | 0 | 0 | Không gặp trong 24 tháng (đo 06/12/2026: 0 NULL ở cả 5 cột); trước #19 các dòng này bị loại mà không cờ nào bật |
| | **Tổng bị loại** | `not is_valid_for_fact` | | **4.147.076 (4,61%)** | |

\* Số dòng bị loại thật đếm theo thứ tự ưu tiên của bảng (mỗi dòng chỉ tính cho lý do đầu tiên nó vi phạm), nên cột này cộng lại đúng bằng tổng. Ví dụ 276 dòng tiền âm đồng thời vi phạm một lý do đứng trước (#1–#3) được tính ở lý do đó.

Ghi chú về #4: kiểm tra mẫu file 2025-05 có 112.544 dòng `total_amount` âm; 77.485 dòng trong đó có một dòng dương đối ứng cùng giờ đón, giờ trả, cùng số tiền. Đây là dấu hiệu của giao dịch hoàn hoặc đảo bút toán, nên loại cả dòng âm không làm mất doanh thu thật.

### 2.2. Dị thường được giữ lại (gắn cờ, xử lý ở DDS/OLAP)

Số dòng trong bảng là số dòng **trong Fact** (sau khi đã loại các dòng ở 2.1).

| # | Dị thường | Quy tắc (cờ staging) | Toàn bộ raw | Còn trong Fact | Cách xử lý |
|---|---|---|---:|---:|---|
| 6 | Thiếu hoặc sai số hành khách (NULL, 0 hoặc âm) | `is_passenger_missing` | 16.364.542 (18,20%) | 14.181.248 | `passenger_count` NULL hoặc âm (#27; dữ liệu thực không có số âm) → 0, xếp vào nhóm khách NONE; loại khỏi trung bình khách/chuyến (`valid_passenger_trips` chỉ đếm khách > 0) |
| 7 | Flex Fare: 5 cột (`passenger_count`, `ratecode_id`, `store_and_fwd_flag`, `congestion_surcharge`, `airport_fee`) cùng NULL | `is_flex_fare`, `is_surcharge_missing` | 15.703.126 (17,47%) | 13.525.377 | Giữ chuyến; phụ phí NULL coi là 0; `ratecode_id` NULL → −2 (Missing code) |
| 8 | Quãng đường bằng 0 | `is_distance_non_positive` | 2.179.263 (2,42%) | 1.849.158 | Giữ (vẫn có doanh thu); loại khỏi trung bình quãng đường và vận tốc |
| 9 | Vận tốc > 100 mph (ngưỡng Rule DQ09) | `is_speed_over_100mph` | 24.361 (0,03%) | 23.637 | Giữ; loại khỏi trung bình vận tốc (`olap_valid_speed`, cùng ngưỡng DQ09) |
| 10 | Chuyến dài hơn 24 giờ | `is_duration_over_24h` | 582 | 570 | Giữ, chỉ gắn cờ |
| 11 | Tổng tiền không khớp các khoản thành phần | `is_total_mismatch` | 384.360 (0,43%) | 105.770 | Giữ; doanh thu dùng `total_amount` gốc. Cờ đã loại trừ các quy luật hợp lệ của TLC (`extra` đã gồm phụ phí ùn tắc, CBD, sân bay) |
| 12 | Mã khu vực 264/265 (không xác định, ngoài NYC) | `is_location_unknown` | 797.317 (0,89%) | 752.779 | Giữ; ánh xạ vào DimLocation (264 Unknown, 265 Outside of NYC); không có hình trên bản đồ |
| 13 | Vendor mã 6, 7 không có trong từ điển TLC bản cũ (chỉ 1, 2) | `is_vendor_unknown` | 562.182 (0,63%) trước #30; nay 0 | 24.822 (đều của vendor 6) | Giữ; từ #30 đặt tên theo từ điển TLC 2025: 6 Myle Technologies (26.051 dòng), 7 Helix (536.131 dòng, không chuyến nào vào Fact, xem #3) |
| 14 | Giờ đón khác tháng của file | `is_pickup_outside_source_month` | 634 | 570 | Giữ nếu vẫn trong 2024–2025; Fact gắn theo ngày đón thật |
| 15 | Nạp trùng hoặc mất dòng khi nạp | `source_row_number` liên tục 1..N mỗi file | 0 | 0 | Kiểm tra bằng dbt test và QA `RAW-DUP-01/02`, `FACT-DUP-01`. Dòng trùng hoàn toàn mọi cột: kiểm tra mẫu file 2024-01 có 0 nhóm (`10_profile_duplicates.sql`) |

### 2.3. Kết quả sau xử lý

- Fact có **0** khóa Unknown (−1) ở cả 11 khóa ngoại: mỗi mã đều có thành viên Dimension riêng (#30): `ratecode_id` NULL của 13.525.377 chuyến Flex Fare → −2 Missing code (trước #30 gộp vào 99); `payment_type` 0 → Flex Fare; nhóm khách NONE; vendor 6, 7 có tên; khu vực 264/265 có dòng riêng với `isonmap = false`.
- Tổng số chuyến, hành khách, doanh thu của 5 OLAP mart khớp Fact (QA `OLAP-REC-01`).

## 3. Lý do chọn phạm vi 2024–2025

Đề bài mô tả nguồn TLC từ 2009 đến 2026. Nhóm chỉ dùng **24 tháng của 2024 và 2025** vì:

1. **Schema đồng nhất.** Từ 2024 các file dùng cùng một bộ cột (khu vực theo `PULocationID`/`DOLocationID`, có `congestion_surcharge`, `airport_fee`); 2025 chỉ thêm `cbd_congestion_fee`, được xử lý bằng một ngoại lệ duy nhất. Dữ liệu các năm cũ khác nhiều: các năm đầu dùng tên cột khác, trước giữa năm 2016 vị trí ghi bằng kinh độ/vĩ độ chứ không theo Taxi Zone, phụ phí ùn tắc chỉ có từ 2019. Gộp các năm đó cần thêm một tầng chuẩn hóa schema và ánh xạ tọa độ sang khu vực, ngoài phạm vi đồ án.
2. **Đủ cho các câu hỏi phân tích.** Câu B4 cần so cùng kỳ năm trước, nên cần ít nhất 2 năm liền nhau; câu B2, B3 so các tháng trong năm. 2024–2025 cũng là 2 năm đầy đủ mới nhất, phản ánh giá cước và phụ phí hiện hành (phí CBD bắt đầu 01/2025).
3. **Năm 2026 chưa đủ.** TLC công bố dữ liệu chậm khoảng 2 tháng, nên 2026 chỉ có một phần năm. Dùng năm dở dang sẽ làm lệch các so sánh theo năm. 2 dòng có giờ đón năm 2026 nằm trong các file 2025 bị loại theo dị thường #1.
4. **Vừa tài nguyên máy cá nhân.** 24 tháng đã là khoảng 90 triệu dòng, file DuckDB khoảng 5,5 GB, chạy trong container giới hạn 6 GB RAM. Toàn bộ 2009–2026 gấp hàng chục lần, không chạy được trên máy của nhóm.

Phạm vi được khai báo ở **một chỗ** (#32): file `dbt/seeds/analysis_period.csv` (bảng `control.analysis_period`). Bộ nạp raw, cờ `is_pickup_out_of_period` và `is_valid_for_fact` của staging, `dim_date`, runner QA và script tải đều đọc file này. Mở rộng sang 2026 chỉ cần sửa file rồi build lại.

## 4. Truy vấn khảo sát

| File (`sql/profiling/`) | Nội dung |
|---|---|
| `02_profile_errors.sql` | Số dòng của từng loại lỗi; kiểm chứng 5 cột NULL trùng đúng tập Flex Fare |
| `03_profile_by_vendor.sql` | Lỗi theo nhà cung cấp |
| `04_profile_negative_fare.sql` | Tiền âm theo hình thức thanh toán |
| `05_profile_nulls.sql` | Số dòng NULL từng cột, khoảng thời gian đón/trả |
| `06_profile_categorical.sql` | Giá trị các cột phân loại |
| `07_profile_outliers.sql` | Giá trị cực đoan, vận tốc > 100 mph, phụ phí âm |
| `08_profile_by_month.sql` | Lỗi theo từng file (tháng) |
| `09_profile_followup.sql` | File có dòng đón ngoài kỳ; giờ "trả trước đón" |
| `10_profile_duplicates.sql` | Dòng trùng hoàn toàn trong một file |
| `11_profile_consistency.sql` | Tổng tiền so với các khoản thành phần; tên trùng của Zone Lookup |

Chạy: `.\tasks.ps1 profile 02_profile_errors.sql`. Số liệu cờ đầy đủ có trong log QA (kiểm tra `STG-VAL-01`).
