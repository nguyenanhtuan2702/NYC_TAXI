# Staging: `raw` → `stage` (dbt trên DuckDB)

Tầng staging nằm giữa dữ liệu thô do Mage nạp (schema `raw`, xem [ingestion.md](ingestion.md)) và kho dữ liệu DDS (Dimension/Fact). Nhiệm vụ: đặt tên và kiểu dữ liệu thống nhất, tính các cột dẫn xuất, **gắn cờ** dữ liệu lỗi. Staging **không lọc dòng**: việc giữ hay bỏ một chuyến đi do tầng DDS quyết định, dựa trên các cờ ở đây.

## Các model

| Model dbt | Đối tượng trong DuckDB | Nguồn | Kiểu |
|---|---|---|---|
| `stg_taxi_zone_lookup` | `stage.stg_taxi_zone_lookup` | `raw.taxi_zone_lookup` | view |
| `stg_yellow_taxi_trips` | `stage.stg_yellow_taxi_trips` | `raw.yellow_tripdata` | view |

Dùng **view** vì DuckDB đọc dữ liệu theo cột rất nhanh: không tốn thêm dung lượng, luôn phản ánh `raw` mới nhất, và DDS chỉ đọc những cột cần. Đo trên 24 tháng (~90 triệu dòng): đếm toàn bộ cờ trên view ~15 s.

Các model Dimension/Fact đọc staging bằng `ref('stg_...')`. Model staging giữ đúng tên cột của bảng stage cũ (`vendor_id`, `pu_location_id`, ...), nên logic DDS không phải sửa.

### `stg_yellow_taxi_trips`

Giữ mọi cột của `raw.yellow_tripdata` (`store_and_fwd_flag` được `upper(trim())`), thêm:

| Cột | Ý nghĩa |
|---|---|
| `source_month` | Tháng của file nguồn, lấy từ tên file (`yellow_tripdata_2024-03.parquet` → `2024-03-01`) |
| `trip_duration_minutes` | `dropoff - pickup` tính bằng phút (âm nếu trả trước đón) |
| `component_total_amount` | Tổng các khoản thành phần (`fare + extra + mta_tax + tip + tolls + improvement + congestion + airport + cbd`, NULL coi là 0) |

**Cờ chất lượng** (kiểu BOOLEAN, luôn true/false):

| Cờ | Điều kiện | Số dòng (24 tháng) |
|---|---|---:|
| `is_vendor_unknown` | `vendor_id` NULL hoặc ngoài 1, 2, 6, 7 (từ điển TLC 2025, #30) | 0 (trước #30: 562.182 dòng của vendor 6, 7) |
| `is_pickup_out_of_period` | giờ đón ngoài kỳ phân tích (seed `analysis_period`, #32; hiện trước 2024-01-01 hoặc từ 2026-01-01) | 59 |
| `is_pickup_outside_source_month` | tháng của giờ đón khác tháng của file | 634 |
| `is_dropoff_before_pickup` | giờ trả sớm hơn giờ đón | 3.810 |
| `is_zero_duration` | giờ trả bằng giờ đón | 556.004 (0,62%) |
| `is_duration_over_24h` | chuyến dài hơn ngưỡng `DQ06` (mặc định 24 giờ) | 582 |
| `is_passenger_missing` | `passenger_count` NULL, 0 hoặc âm (#27) | 16.364.542 (18,20%) |
| `is_distance_non_positive` | `trip_distance <= 0` | 2.179.263 (2,42%) |
| `is_speed_over_100mph` | vận tốc > ngưỡng `DQ09` (mặc định 100 mph), thời lượng làm tròn 2 chữ số như Fact | 24.361 (0,03%) |
| `is_negative_amount` | `fare_amount` hoặc `total_amount` âm | 3.587.479 (3,99%) |
| `is_surcharge_missing` | `congestion_surcharge` NULL (Flex Fare): không kiểm tra được tổng tiền | 15.703.126 (17,47%) |
| `is_total_mismatch` | tổng tiền không khớp (xem bên dưới) | 384.360 (0,43%) |
| `is_location_unknown` | mã đón **hoặc** mã trả (xét độc lập, #30) là NULL, 264, 265 hoặc ngoài 1–263 | 797.317 (0,89%) |
| `is_flex_fare` | `payment_type = 0` | 15.703.126 (17,47%) |
| `is_required_value_missing` | giờ đón, giờ trả, `fare_amount`, `total_amount` hoặc `trip_distance` NULL (#19) | 0 |
| `is_distance_negative` | `trip_distance < 0` (#19) | 0 |
| **`is_valid_for_fact`** | **không** vi phạm Rule `EXCLUDE_FROM_FACT` nào (DQ02, DQ04, DQ05, DQ10, DQ15, DQ16): trả sau đón, đón trong kỳ, `fare`, `total`, quãng đường không âm, không giá trị bắt buộc nào NULL | **85.745.246 (95,39%)** |

Tổng: 89.892.322 dòng (24 tháng, đo 18/11/2026; hai cờ cuối đo 06/12/2026). Một dòng có thể bật nhiều cờ.

**Cờ với NULL (#19).** Mỗi cờ viết dạng `coalesce(điều kiện, false)`: so sánh với NULL cho NULL, nên cờ thành `false`. Trước đây điều này làm một dòng thiếu giờ đón hoặc thiếu `fare` bị `is_valid_for_fact` loại khỏi Fact mà **không cờ nào bật**: bảng thống kê Rule không giải thích được vì sao dòng đó mất. Quãng đường âm cũng chỉ nằm trong `is_valid_for_fact`, không có cờ riêng. Giờ hai trường hợp này có cờ riêng (DQ15, DQ16), và `is_valid_for_fact` được **suy ra từ chính các cờ** `EXCLUDE_FROM_FACT`, nên mọi dòng bị loại đều có ít nhất một cờ giải thích. Dữ liệu 24 tháng hiện không có dòng nào như vậy (0 dòng), nên số dòng Fact không đổi; unit test `ut_stg_null_and_negative_values` kiểm tra bằng dữ liệu giả lập.

**Số khách âm (#27).** `is_passenger_missing` bật cả khi `passenger_count` âm. Fact ghi 0 khách và nhóm `NONE` cho NULL, 0 và số âm (trước đây số âm làm giảm tổng hành khách và không khớp nhóm nào, rơi vào khóa −1). Dữ liệu thực không có số âm; unit test `ut_fact_passenger_negative` kiểm tra.

**Về `is_total_mismatch`:** cộng thẳng các khoản thành phần cho ~28,8 triệu dòng "lệch" (32%). Phân tích cho thấy gần như toàn bộ thuộc hai quy luật của dữ liệu TLC:
1. Flex Fare (`payment_type = 0`): các cột phụ phí NULL nhưng `total` vẫn gồm phụ phí → tách thành cờ `is_surcharge_missing`.
2. Ở nhiều dòng, `extra` đã gồm sẵn phụ phí ùn tắc, CBD và/hoặc sân bay → công thức cộng hai lần (lệch đúng −2,50; −3,25; −1,75...).

Vì vậy `is_total_mismatch` chỉ bật khi `total` không khớp **bất kỳ** cách tính nào sau: tổng thành phần; trừ (ùn tắc + CBD); trừ sân bay; trừ cả ba. Đây là quy luật quan sát từ dữ liệu, không phải định nghĩa chính thức của TLC.

### Bảng Rule (`dbt/seeds/dq_rules.csv`, #1, #2, #3, #9, #28, #29)

Mỗi cờ ở trên là một **Rule** khai báo trong seed `dq_rules` (bảng `dq.dq_rules`): mã `DQ01`–`DQ16`, tên, cờ tương ứng (`flag_column`), cách xử lý (`rule_type`), ngưỡng và đơn vị.

| `rule_type` | Ý nghĩa | Rule |
|---|---|---|
| `EXCLUDE_FROM_FACT` | Dòng vi phạm không vào Fact (`is_valid_for_fact = false`) | DQ02, DQ04, DQ05, DQ10, DQ15, DQ16 |
| `EXCLUDE_FROM_AVG` | Giữ trong Fact, loại khỏi phép tính trung bình liên quan | DQ07 (khách), DQ08 (quãng đường), DQ09 (vận tốc) |
| `FLAG_ONLY` | Chỉ gắn cờ | DQ01, DQ03, DQ06, DQ11, DQ12, DQ13, DQ14 |

**Ngưỡng đọc từ bảng, không viết cố định trong SQL.** Ba Rule có ngưỡng:

| Rule | Cờ | Ngưỡng mặc định | Dùng ở |
|---|---|---|---|
| `DQ06` | `is_duration_over_24h` | 1440 phút | staging |
| `DQ09` | `is_speed_over_100mph` | 100 mph | staging **và** vận tốc hợp lệ của OLAP mart (`olap_valid_speed`) |
| `DQ12` | `is_total_mismatch` | 0,01 USD | staging |

SQL lấy ngưỡng bằng macro `dq_threshold('DQ09')` (`dbt/macros/dq_rules.sql`), là một truy vấn con đọc `dq.dq_rules` lúc chạy. **Đổi ngưỡng:** sửa cột `threshold_value` trong `dbt/seeds/dq_rules.csv`, rồi chạy `.\tasks.ps1 dbt-build` (hoặc `.\tasks.ps1 e2e`). Không cần sửa SQL. Tên cờ giữ nguyên (`..._24h`, `..._100mph`) để không làm hỏng các bước sau, dù ngưỡng thật có thể khác.

**Ngưỡng 100 mph thống nhất giữa hai tầng (#28, #29).** Trước đây staging tính vận tốc bằng thời lượng chưa làm tròn, còn mart tính từ cột `tripdurationminutes` của Fact (làm tròn 2 chữ số), và ngưỡng 100 viết cố định ở hai nơi. Kết quả số chuyến vượt ngưỡng ở hai tầng lệch nhau 48 (23.685 so với 23.637 chuyến trong Fact); tính từng chuyến thì 54 chuyến quanh mốc 100 mph bị xếp khác nhau (51 chuyến chỉ cách cũ gắn cờ, 3 chuyến chỉ cách mới gắn cờ). Giờ cả hai dùng chung macro `trip_speed_mph`, cùng độ chính xác (thời lượng làm tròn 2 chữ số) và cùng ngưỡng `DQ09`. Test `assert_speed_rule_consistent_across_layers` kiểm tra số chuyến có vận tốc hợp lệ ở mart bằng số chuyến không bật cờ ở staging.

**Thống kê vi phạm theo Rule (#3):** bảng `dq.dq_rule_violations`, một dòng cho mỗi Rule × tháng của file nguồn: `violated_rows`, `violated_pct`, `violated_rows_in_fact` (vi phạm nhưng vẫn trong Fact), `violated_rows_not_in_fact`, kèm ngưỡng đang dùng. Cờ lấy tự động từ các cột `is_*` của staging; cờ chưa có Rule hoặc Rule không có cờ đều làm test `assert_dq_rules_match_flags` FAIL.

```powershell
.\tasks.ps1 sql "select rule_id, rule_name, any_value(threshold_value) nguong, sum(violated_rows) vi_pham, sum(violated_rows_not_in_fact) khong_vao_fact from dq.dq_rule_violations group by all order by rule_id"
```

**Ca test đổi ngưỡng (#9):** unit test dbt `ut_stg_rule_thresholds_default` và `ut_stg_rule_thresholds_changed` (trong `models/staging/schema.yml`) chạy cùng 5 chuyến giả lập với ngưỡng mặc định và với ngưỡng đã đổi (DQ06 = 20 phút, DQ09 = 50 mph, DQ12 = 1 USD); cờ phải đổi theo ngưỡng. Chạy riêng: `.\tasks.ps1 dbt-test "stg_yellow_taxi_trips,test_type:unit"`.

**`rule_type` khớp code:** danh sách cờ `EXCLUDE_FROM_FACT` trong seed phải trùng đúng 6 cờ mà staging dùng để tính `is_valid_for_fact` (test `assert_fact_exclusion_matches_rules`). Đổi `rule_type` của một Rule sang `EXCLUDE_FROM_FACT` mà không sửa staging thì test báo, vì bảng Rule sẽ mô tả sai điều Fact thật sự làm.

**Kỳ phân tích (#32)** đọc từ seed `analysis_period` (`dbt/seeds/analysis_period.csv`) bằng macro `analysis_period_start()` / `analysis_period_end()` (`dbt/macros/analysis_period.sql`), giống cách đọc ngưỡng. Unit test `ut_stg_analysis_period_changed` thu kỳ về một tháng (02/2024) và kiểm cờ `is_pickup_out_of_period` đổi theo mà không sửa SQL.

### `stg_taxi_zone_lookup`

`trim()` các cột chữ, giữ nguyên giá trị nguồn (kể cả `N/A`, `Unknown`), thêm `is_unknown_zone` cho mã 264 (Unknown) và 265 (Outside of NYC).

## Chạy

Container phải đang chạy và **không có pipeline Mage nào đang ghi** (DuckDB chỉ cho một tiến trình ghi).

```powershell
.\tasks.ps1 dbt-build staging        # build 2 view + chạy 19 test (15 data test + 4 unit test)
.\tasks.ps1 dbt-test staging         # chỉ chạy test
```

Lệnh tương đương: `docker compose exec -T -w /home/src/dbt mage dbt build --select staging --profiles-dir .`

## Test

| Test | Kiểm tra |
|---|---|
| `not_null` | `source_file_name`, `source_row_number`, `batch_id`, `source_month`; `location_id`, `borough` của zone |
| `unique` | `stg_taxi_zone_lookup.location_id` |
| `relationships` (mức cảnh báo) | `pu_location_id`, `do_location_id` có trong Zone Lookup |
| `assert_stg_trips_match_raw` | số dòng theo từng file của staging bằng raw (staging không lọc, không nhân bản) |
| `assert_stg_trips_unique_source_row` | mỗi file có `source_row_number` liên tục 1..N (`min = 1`, `max = N`, tổng = N(N+1)/2, tổng bình phương = N(N+1)(2N+1)/6): bắt lỗi nạp trùng hoặc mất dòng, kể cả dòng trùng bù đúng dòng mất |

Kết quả 18/11/2026 trên 24 tháng: 13/13 PASS, ~12 s. Test trùng dòng ban đầu viết bằng `GROUP BY (file, số dòng)` mất 122 s; cách kiểm tra theo `min/max/sum` cho cùng kết luận với các lỗi thực tế trong < 1 s. Ngày 04/12/2026 thêm tổng bình phương (vẫn < 1 s) vì chỉ so tổng thì một dòng trùng có thể bù đúng một dòng mất; kiểm tra tuyệt đối bằng đếm distinct nằm trong runner QA (`RAW-DUP-02`).

## Kiểm tra nhanh

```powershell
.\tasks.ps1 sql "select count(*) tong, count(*) filter (where is_valid_for_fact) giu_lai, count(*) filter (where is_total_mismatch) lech_tien from stage.stg_yellow_taxi_trips"
```

## Profiling dữ liệu thô (`sql/profiling/`)

Các truy vấn đo lỗi trên `raw.yellow_tripdata` / `raw.taxi_zone_lookup`. Quy tắc các cờ staging lấy từ đây.

```powershell
.\tasks.ps1 profile 02_profile_errors.sql
```

`tasks.ps1 profile` chạy lần lượt mọi câu lệnh trong file và in kết quả của từng câu (qua `sql/run_sql.py`, chế độ chỉ đọc).

| File | Khảo sát | Thời gian (24 tháng) |
|---|---|---:|
| `02_profile_errors.sql` | Số dòng của từng loại lỗi; kiểm chứng 5 cột NULL trùng đúng tập Flex Fare | 10 s |
| `03_profile_by_vendor.sql` | Lỗi theo nhà cung cấp | 3 s |
| `04_profile_negative_fare.sql` | `fare_amount` âm và `total_amount` âm theo loại thanh toán | 3 s |
| `05_profile_nulls.sql` | Số dòng NULL từng cột, khoảng thời gian đón/trả | 9 s |
| `06_profile_categorical.sql` | Giá trị của các cột phân loại | 3 s |
| `07_profile_outliers.sql` | Giá trị cực đoan, vận tốc > 100 mph, phụ phí âm | 14 s |
| `08_profile_by_month.sql` | Lỗi theo từng file (tháng) | 7 s |
| `09_profile_followup.sql` | File có dòng đón ngoài kỳ; top 5 giờ "trả trước đón" ở 11/2024, 11/2025 | 3 s |
| `10_profile_duplicates.sql` | Nhóm dòng trùng hoàn toàn trong **một file**; chọn tháng bằng tham số, vd `.\tasks.ps1 profile 10_profile_duplicates.sql 2024-03` (#38; bỏ tháng thì quét tháng đầu kỳ) | 4 s |
| `11_profile_consistency.sql` | Tổng tiền so với các khoản thành phần; thống kê và tên trùng của Zone Lookup | 4 s |

## Lưu ý

- Staging là view: đổi logic thì chạy lại `dbt build --select staging`, không cần nạp lại dữ liệu.
- `dbt` và pipeline Mage không chạy cùng lúc (khóa file DuckDB).
- dbt dùng thư mục tạm mặc định của DuckDB `data/warehouse/nyc_taxi.duckdb.tmp` (dbt-duckdb không cho đặt `temp_directory` qua `settings`).
