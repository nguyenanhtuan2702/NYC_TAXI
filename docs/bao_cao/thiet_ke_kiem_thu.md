# Thiết kế bộ kiểm thử

> Phần báo cáo "Thiết kế bộ kiểm thử". Chi tiết kỹ thuật và cách chạy: `docs/guides/testing.md`. Log kết quả: `docs/test_plans_and_logs/runs/`.

## 1. Chiến lược

Kho dữ liệu có hai lớp kiểm thử độc lập, bổ sung cho nhau:

| Lớp | Công cụ | Chạy khi nào | Phạm vi | Khi lỗi |
|---|---|---|---|---|
| **Lớp 1: dbt test** | `dbt build` (schema test trong `schema.yml` + singular test trong `dbt/tests/`) | Mỗi lần build model, ngay sau model được test | Từng model: khóa, NOT NULL, quan hệ, quy tắc nghiệp vụ | Model phía sau không build, pipeline dừng |
| **Lớp 2: Runner QA** | `tests/run_quality_tests.py` (Python, DuckDB chỉ đọc) | Sau `dbt build`, **trước khi xuất dữ liệu cho Power BI** (bước 5 của pipeline `nyc_taxi_e2e`) | Xuyên tầng `raw → stage → dds → olap`: đối chiếu số dòng, nhật ký nạp, hợp đồng schema | FAIL hoặc kiểm tra bắt buộc bị BLOCKED: pipeline dừng, Power BI giữ dữ liệu cũ |

Lý do có lớp 2: dbt test chỉ thấy từng model. Runner QA kiểm tra những điều dbt không thấy: nhật ký nạp `control.etl_control` khớp số dòng thật, hợp đồng schema của tầng raw (do Mage tạo, không do dbt), kết nối thật sự chỉ đọc. Runner cũng chạy được độc lập (`.\tasks.ps1 qa`) để kiểm tra kho bất kỳ lúc nào.

### 1.1. Mức kiểm thử của runner QA

| Suite | Gồm | Dùng khi |
|---|---|---|
| `static` | Kiểm tra file trong repo, không mở database | Kiểm tra nhanh repo |
| `preflight` | `static` + mở DuckDB chỉ đọc, chứng minh lệnh ghi bị từ chối | Kiểm tra môi trường |
| `smoke` | `preflight` + mọi bảng/view tồn tại và có dữ liệu; 8 Dimension đủ cột, có đúng một dòng Unknown | Sau mỗi lượt chạy |
| `deep` / `all` | `smoke` + đối chiếu số dòng, khóa, SCD2, mart | Pipeline (mặc định `all`) |
| `full` | `all` + các kiểm tra quét toàn bảng lớn (đánh dấu ✔ ở cột "Quét lớn") | Nghiệm thu, trước khi nộp |

**Cổng chặn giữa các tầng:** deep của một tầng chỉ chạy khi mọi bảng của tầng đó và tầng phụ thuộc đã qua smoke. Nếu không, tầng đó ghi `BLOCKED`.

### 1.2. Trạng thái, kiểm tra bắt buộc và mã thoát

Trạng thái mỗi kiểm tra: `PASS`, `FAIL`, `BLOCKED` (không chạy được vì điều kiện trước chưa đạt, vd không mở được database), `NOT RUN` (cần bật quét lớn), `NOT APPLICABLE`.

**Mọi kiểm tra đều bắt buộc**, trừ các mã khai báo trong `OPTIONAL_TESTS` kèm lý do. Hiện chỉ có `PF-COMPOSE-01` (kiểm tra cú pháp `docker-compose.yml` trên máy host, không liên quan đến dữ liệu) là không bắt buộc. Kiểm tra bắt buộc bị `BLOCKED` nghĩa là chưa chứng minh được dữ liệu đúng, nên được xử lý như lỗi.

| Mã thoát | Kết quả chung | Điều kiện | Pipeline |
|---:|---|---|---|
| 0 | `PASS` / `PARTIAL` | Không FAIL, không BLOCKED | Xuất dữ liệu cho Power BI |
| 1 | `FAIL` | Có ít nhất một FAIL | **Dừng** |
| 2 | `WARN` | Chỉ có BLOCKED ở kiểm tra không bắt buộc | Cảnh báo, xuất dữ liệu |
| 3 | `BLOCKED` | Có kiểm tra bắt buộc bị BLOCKED | **Dừng** |

### 1.3. Nguyên tắc an toàn

- Runner mở DuckDB bằng `read_only=True`; kiểm tra `PF-DB-READONLY` thử một lệnh `CREATE TABLE` và yêu cầu nó bị từ chối.
- Runner không gọi Mage, dbt, DDL hay DML.
- Mỗi lượt ghi log JSON + Markdown có thời điểm, trạng thái, kỳ vọng, giá trị thực tế và thời gian của từng kiểm tra.

## 2. Bảng test case: Runner QA

Danh sách lấy từ log QA full 06/12/2026: **58 kiểm tra**. Cột "Quét lớn" ✔: chỉ chạy với `qa full`.

| Mã | Tầng | Bắt buộc | Quét lớn | Kiểm tra | Kỳ vọng |
|---|---|:---:|:---:|---|---|
| `PF-REPO-01` | Preflight | ✔ |  | File cần thiết của repo | DDL, pipeline Mage, project dbt và Zone CSV có trong repo |
| `PF-CFG-01` (mới) | Preflight | ✔ |  | Cấu hình kỳ phân tích và mapping cột hợp lệ (#32, #35) | `analysis_period.csv` đúng 1 dòng, ngày đầu tháng, đầu ≤ cuối; `raw_trip_column_mapping.csv` khớp hợp đồng schema `raw.yellow_tripdata` (đủ 20 cột nghiệp vụ, đúng kiểu) |
| `PF-ENGINE-01` | Preflight | ✔ |  | Engine kho dữ liệu là DuckDB | docker-compose.yml cấu hình DUCKDB_PATH và không còn service PostgreSQL |
| `PF-COMPOSE-01` | Preflight |  |  | docker compose config hợp lệ | docker compose config --quiet thành công |
| `PF-DB-DRIVER` | Preflight | ✔ |  | Thư viện duckdb | duckdb 1.5.x (cùng phiên bản với Mage và dbt) |
| `PF-DB-CONNECT` | Preflight | ✔ |  | Mở file DuckDB | Mở được ở chế độ read_only |
| `PF-DB-READONLY` | Preflight | ✔ |  | Kết nối chỉ đọc | Lệnh ghi bị từ chối |
| `SM-raw.yellow_tripdata` | Smoke raw | ✔ |  | raw.yellow_tripdata tồn tại và có dữ liệu | Đọc được, số dòng > 0 |
| `SM-raw.taxi_zone_lookup` | Smoke raw | ✔ |  | raw.taxi_zone_lookup tồn tại và có dữ liệu | Đọc được, số dòng > 0 |
| `SM-control.etl_control` | Smoke raw | ✔ |  | control.etl_control tồn tại và có dữ liệu | Đọc được, số dòng > 0 |
| `SM-stage.stg_yellow_taxi_trips` | Smoke stage | ✔ |  | stage.stg_yellow_taxi_trips tồn tại và có dữ liệu | Đọc được, số dòng > 0 |
| `SM-stage.stg_taxi_zone_lookup` | Smoke stage | ✔ |  | stage.stg_taxi_zone_lookup tồn tại và có dữ liệu | Đọc được, số dòng > 0 |
| `SM-snapshots.snap_taxi_zone_lookup` | Smoke snapshot | ✔ |  | snapshots.snap_taxi_zone_lookup tồn tại và có dữ liệu | Đọc được, số dòng > 0 |
| `SM-dds.facttaxitrip` | Smoke fact | ✔ |  | dds.facttaxitrip tồn tại và có dữ liệu | Đọc được, số dòng > 0 |
| `SM-olap.mart_trips_daily` | Smoke olap | ✔ |  | olap.mart_trips_daily tồn tại và có dữ liệu | Đọc được, số dòng > 0 |
| `SM-olap.mart_hourly_activity` | Smoke olap | ✔ |  | olap.mart_hourly_activity tồn tại và có dữ liệu | Đọc được, số dòng > 0 |
| `SM-olap.mart_routes_monthly` | Smoke olap | ✔ |  | olap.mart_routes_monthly tồn tại và có dữ liệu | Đọc được, số dòng > 0 |
| `SM-olap.mart_trip_profile` | Smoke olap | ✔ |  | olap.mart_trip_profile tồn tại và có dữ liệu | Đọc được, số dòng > 0 |
| `SM-olap.mart_monthly_kpi` | Smoke olap | ✔ |  | olap.mart_monthly_kpi tồn tại và có dữ liệu | Đọc được, số dòng > 0 |
| `SM-DimDate` | Smoke dimension | ✔ |  | DimDate đủ cột và có đúng một dòng Unknown (-1) | Đủ cột; một dòng SK = -1 |
| `SM-DimTime` | Smoke dimension | ✔ |  | DimTime đủ cột và có đúng một dòng Unknown (-1) | Đủ cột; một dòng SK = -1 |
| `SM-DimLocation` | Smoke dimension | ✔ |  | DimLocation đủ cột và có đúng một dòng Unknown (-1) | Đủ cột; một dòng SK = -1 |
| `SM-DimVendor` | Smoke dimension | ✔ |  | DimVendor đủ cột và có đúng một dòng Unknown (-1) | Đủ cột; một dòng SK = -1 |
| `SM-DimPaymentType` | Smoke dimension | ✔ |  | DimPaymentType đủ cột và có đúng một dòng Unknown (-1) | Đủ cột; một dòng SK = -1 |
| `SM-DimRateCode` | Smoke dimension | ✔ |  | DimRateCode đủ cột và có đúng một dòng Unknown (-1) | Đủ cột; một dòng SK = -1 |
| `SM-DimPassengerGroup` | Smoke dimension | ✔ |  | DimPassengerGroup đủ cột và có đúng một dòng Unknown (-1) | Đủ cột; một dòng SK = -1 |
| `SM-DimDistanceGroup` | Smoke dimension | ✔ |  | DimDistanceGroup đủ cột và có đúng một dòng Unknown (-1) | Đủ cột; một dòng SK = -1 |
| `RAW-SCH-01` | Deep raw | ✔ |  | Hợp đồng schema raw.yellow_tripdata | Cột và kiểu khớp sql/ddl/02_create_raw.sql |
| `RAW-SCH-02` | Deep raw | ✔ |  | Hợp đồng schema raw.taxi_zone_lookup | Cột và kiểu khớp sql/ddl/02_create_raw.sql |
| `RAW-CMP-01` | Deep raw | ✔ |  | Cột kiểm toán NOT NULL theo schema | source_file_name, load_datetime NOT NULL ở cả hai bảng raw |
| `RAW-REC-01` | Deep raw | ✔ |  | Nhật ký nạp thành công tự khớp | Lượt SUCCESS có rows_read = rows_loaded, rows_rejected = 0 |
| `RAW-REC-02` | Deep raw | ✔ |  | Lượt nạp gần nhất của mỗi file đều SUCCESS | Không file nào có lượt nạp cuối cùng FAILED |
| `RAW-REC-03` | Deep raw | ✔ |  | Số dòng raw theo file = lượt nạp SUCCESS gần nhất | Mỗi file: count(*) trong raw = rows_loaded của lượt nạp cuối |
| `RAW-DUP-01` | Deep raw | ✔ |  | source_row_number liên tục 1..N trong mỗi file | Không nạp trùng, không mất dòng (min = 1, max = N, tổng = N(N+1)/2, tổng bình phương = N(N+1)(2N+1)/6) |
| `RAW-DUP-02 (mới)` | Deep raw | ✔ | ✔ | source_row_number không trùng trong mỗi file (đếm distinct) | Mỗi file: count(distinct source_row_number) = count(*) (chặn chắc chắn dòng trùng bù dòng mất) |
| `STG-REC-01` | Deep stage | ✔ |  | Staging giữ đủ dòng của raw | count(stage) = count(raw) |
| `STG-KEY-01` | Deep stage | ✔ |  | location_id của Zone Lookup duy nhất, không NULL | 0 trùng, 0 NULL |
| `STG-VAL-01` | Deep stage | ✔ | ✔ | Thống kê cờ chất lượng staging (cờ không NULL) | Mọi cờ is_* là true/false; ghi nhận số dòng từng cờ |
| `DIM-SCH-DimDate` | Deep dimension | ✔ |  | DimDate: SK, khóa tự nhiên, số dòng | SK và (fulldate) không NULL, không trùng; 763 dòng |
| `DIM-SCH-DimTime` | Deep dimension | ✔ |  | DimTime: SK, khóa tự nhiên, số dòng | SK và (hour, minute) không NULL, không trùng; 1441 dòng |
| `DIM-SCH-DimLocation` | Deep dimension | ✔ |  | DimLocation: SK, khóa tự nhiên, số dòng | SK và (locationid, versionno) không NULL, không trùng |
| `DIM-SCH-DimVendor` | Deep dimension | ✔ |  | DimVendor: SK, khóa tự nhiên, số dòng | SK và (vendorid) không NULL, không trùng |
| `DIM-SCH-DimPaymentType` | Deep dimension | ✔ |  | DimPaymentType: SK, khóa tự nhiên, số dòng | SK và (paymenttypeid) không NULL, không trùng |
| `DIM-SCH-DimRateCode` | Deep dimension | ✔ |  | DimRateCode: SK, khóa tự nhiên, số dòng | SK và (ratecodeid) không NULL, không trùng |
| `DIM-SCH-DimPassengerGroup` | Deep dimension | ✔ |  | DimPassengerGroup: SK, khóa tự nhiên, số dòng | SK và (passengergroupcode) không NULL, không trùng; 5 dòng |
| `DIM-SCH-DimDistanceGroup` | Deep dimension | ✔ |  | DimDistanceGroup: SK, khóa tự nhiên, số dòng | SK và (distancegroupcode) không NULL, không trùng; 4 dòng |
| `DIM-SCD-01` | Deep dimension | ✔ |  | DimLocation SCD Type 2 hợp lệ | Mỗi LocationID: đúng 1 bản hiện hành, các bản nối liền, bản đầu từ 1900-01-01 |
| `DIM-SCD-02` | Deep dimension | ✔ |  | DimLocation có đủ mọi phiên bản của snapshot | Số dòng snapshot = số dòng DimLocation (trừ 3 dòng đặc biệt −1, −2, −3) |
| `DIM-MAP-02` | Deep dimension | ✔ |  | Nhãn tách Unknown (#30) | Vendor theo từ điển TLC 2025 (1, 2, 6, 7); payment 0 = Flex Fare; ratecode 99 = Unknown; SK −2 = Missing code; mã lạ = Unmapped code; `isonmap` chỉ đúng với khu vực 1–263 |
| `DIM-MAP-01` | Deep dimension | ✔ | ✔ | Mọi mã trong staging có trong Dimension | Location, vendor, payment, ratecode của staging đều có dòng Dimension |
| `FACT-KEY-01` | Deep fact | ✔ |  | Fact không có khóa Unknown (-1) | 0 dòng -1 ở cả 11 khóa (sau khi thêm nhóm NONE và mở rộng DimDate) |
| `FACT-VAL-01` | Deep fact | ✔ |  | Measure của Fact tuân thủ quy tắc is_valid_for_fact | TotalTrips = 1; trả sau đón; đón trong kỳ phân tích (đọc từ `analysis_period.csv`, #32); tiền, quãng đường không âm |
| `FACT-REC-01` | Deep fact | ✔ | ✔ | Fact theo file khớp staging is_valid_for_fact | Mỗi file: số dòng, tổng và tổng bình phương sourcerownumber bằng staging |
| `FACT-DUP-01 (mới)` | Deep fact | ✔ | ✔ | Fact không trùng (file, sourcerownumber) | count(distinct (sourcefilename, sourcerownumber)) = count(*) |
| `FACT-REF-01` | Deep fact | ✔ | ✔ | Mọi khóa của Fact có trong Dimension | 0 khóa mồ côi ở cả 11 khóa ngoại |
| `OLAP-REC-01` | Deep olap | ✔ |  | Tổng của mọi mart khớp Fact | Số chuyến, hành khách bằng nhau; doanh thu lệch < 1 USD |
| `OLAP-KPI-01` | Deep olap | ✔ |  | mart_monthly_kpi: tháng duy nhất, liên tục | Không trùng tháng; mọi tháng (trừ tháng đầu) có số liệu tháng trước |
| `OLAP-SCH-01` (mới) | Deep olap | ✔ |  | Mart đủ cột Power BI cần, không có kiểu HUGEINT | Mỗi mart có mọi cột trong MART_CONTRACT (gồm cột mới #6, #7, #12); không cột nào kiểu HUGEINT |

## 3. Bảng test case: dbt test

`dbt build` gồm **151 nút**: 17 model, 3 seed, 1 snapshot, **7 unit test** và **123 data test** (109 schema test + 14 singular test). Lượt `dbt build --full-refresh` ngày 06/12/2026 sau #19, #27, #32, #35: **151/151 PASS**.

Lịch sử: 98 nút ban đầu → 107 nút sau phần mart #6, #7, #12 của Vân (8 `not_null` cho cột mới, singular test `assert_trip_profile_speed_valid`) → 124 nút sau bảng Rule #1, #2, #3, #9, #28, #29 (seed `dq_rules` và 6 schema test của nó, model `dq_rule_violations` và 4 `not_null`, 3 singular test, 2 unit test) → 136 nút sau phần #4, #26, #30, #34, #37 của Vân (4 `relationships` để Fact đủ 11 khóa ngoại, 4 `not_null` cho khóa Fact, 1 `not_null` cho `isonmap`, singular test `assert_zone_lookup_valid`, 2 unit test của Fact) → 151 nút sau #19, #27, #32, #35 (2 seed cấu hình `analysis_period`, `raw_trip_column_mapping` và 7 schema test của chúng, 3 singular test, 3 unit test).

### 3.1. Schema test theo model

| Tầng | Model | unique | not_null | relationships | accepted_values |
|---|---|---:|---:|---:|---:|
| Staging | `stg_yellow_taxi_trips` | | 4 | 2 (mức cảnh báo) | |
| Staging | `stg_taxi_zone_lookup` | 1 | 2 | | |
| Dimension | `dim_date` | 2 | 2 | | |
| Dimension | `dim_time` | 1 | 1 | | |
| Dimension | `dim_location` | 1 | 7 | | |
| Dimension | `dim_vendor` | 2 | 2 | | |
| Dimension | `dim_payment_type` | 2 | 2 | | |
| Dimension | `dim_rate_code` | 2 | 2 | | |
| Dimension | `dim_passenger_group` | 2 | 2 | | |
| Dimension | `dim_distance_group` | 2 | 2 | | |
| Fact | `fact_taxi_trips` | | 13 | 11 | |
| OLAP | `mart_trips_daily` | | 6 | | |
| OLAP | `mart_hourly_activity` | | 8 | | 1 |
| OLAP | `mart_routes_monthly` | | 2 | | |
| OLAP | `mart_trip_profile` | | 6 | | |
| OLAP | `mart_monthly_kpi` | 1 | 1 | | |
| Rule | seed `dq_rules` | 2 | 3 | | 1 |
| Rule | `dq_rule_violations` | | 4 | | |
| Cấu hình | seed `analysis_period` (#32) | | 2 | | |
| Cấu hình | seed `raw_trip_column_mapping` (#35) | 1 | 3 | | 1 |
| | **Tổng** | **19** | **74** | **13** | **3** |

### 3.2. Singular test

| Mã | Tầng | Kiểm tra | Kỳ vọng (PASS khi truy vấn trả 0 dòng) |
|---|---|---|---|
| `assert_stg_trips_match_raw` | Staging | Staging không lọc, không nhân bản dòng | Số dòng theo từng file của staging = raw |
| `assert_stg_trips_unique_source_row` | Staging | `source_row_number` đúng 1..N trong mỗi file | min = 1, max = N, tổng = N(N+1)/2, tổng bình phương = N(N+1)(2N+1)/6 |
| `assert_unknown_member_exists` | Dimension | Mỗi Dimension có các dòng đặc biệt (#30) | Đúng 1 dòng SK = −1 ở cả 8 Dimension; Dimension có mã nguồn có thể NULL (khu vực, vendor, thanh toán, mã giá) có thêm đúng 1 dòng −2 Missing code và 1 dòng −3 Unmapped code |
| `assert_zone_lookup_valid` | Staging | Zone Lookup dùng được cho DimLocation (#26) | `location_id` không NULL, không trùng; `borough`, `zone` không rỗng sau khi trim; có ít nhất 1 dòng |
| `assert_dim_location_scd2_valid` | Dimension | DimLocation SCD Type 2 hợp lệ | Mỗi LocationID: 1 bản hiện hành, ValidTo = 9999-12-31, các bản nối liền, bản đầu từ 1900-01-01, VersionNo liên tục |
| `assert_fact_matches_staging` | Fact | Fact giữ đúng các dòng hợp lệ | Số dòng Fact theo file = số dòng staging có `is_valid_for_fact` |
| `assert_olap_marts_reconcile_fact` | OLAP | Mart không mất, không nhân dòng | Tổng chuyến, hành khách bằng Fact; doanh thu lệch < 1 USD; `mart_hourly_activity` đủ 2 vai trò |
| `assert_trip_profile_speed_valid` | OLAP | Vận tốc tổng thể B1 (#7) lấy đúng tập chuyến hợp lệ | Nhóm có chuyến hợp lệ: `valid_speed_distance / valid_speed_hours` trong (0, ngưỡng DQ09]; nhóm không có: hai tổng bằng 0 |
| `assert_dq_rules_thresholds_present` | Rule | Rule có ngưỡng được SQL dùng (DQ06, DQ09, DQ12) có trong seed và có ngưỡng | Không Rule nào thiếu ngưỡng; mọi ngưỡng > 0 |
| `assert_dq_rules_match_flags` | Rule | Mỗi cờ `is_*` của staging có đúng một Rule và ngược lại | Không cờ thiếu Rule, không Rule thiếu cờ; tổng dòng mỗi Rule = số dòng staging |
| `assert_speed_rule_consistent_across_layers` | Rule | Ngưỡng vận tốc khớp giữa hai tầng (#28, #29) | Số chuyến có vận tốc hợp lệ ở mart = số chuyến thuộc Fact không bật cờ `is_speed_over_100mph` ở staging |
| `assert_fact_exclusion_matches_rules` (mới) | Rule | Điều kiện loại khỏi Fact khớp bảng Rule (#19) | Tập cờ có `rule_type = EXCLUDE_FROM_FACT` trong seed = đúng 6 cờ mà `is_valid_for_fact` dùng (DQ02, DQ04, DQ05, DQ10, DQ15, DQ16) |
| `assert_analysis_period_valid` (mới) | Cấu hình | Kỳ phân tích hợp lệ và `dim_date` phủ đúng kỳ (#32) | Seed đúng 1 dòng, ngày 01, đầu ≤ cuối; `dim_date` có đủ từng ngày từ đầu kỳ tới hết tháng thứ 2 sau cuối kỳ, không thiếu, không thừa |
| `assert_raw_mapping_matches_raw_table` (mới) | Cấu hình | Mapping cột khớp bảng raw thật (#35) | Mỗi cột nghiệp vụ của `raw.yellow_tripdata` có đúng một dòng mapping cùng kiểu, và ngược lại |

### 3.3. Unit test: ca test đổi ngưỡng (#9)

Cùng 5 chuyến giả lập (nguồn `raw.yellow_tripdata` và seed `dq_rules` đều được giả lập, không đọc kho thật), chạy hai lần với hai bộ ngưỡng. Cờ phải đổi theo ngưỡng mà không sửa SQL.

| Chuyến | Đặc điểm | Ngưỡng mặc định (DQ06 = 1440 phút, DQ09 = 100 mph, DQ12 = 0,01 USD) | Ngưỡng đã đổi (DQ06 = 20 phút, DQ09 = 50 mph, DQ12 = 1 USD) |
|---:|---|---|---|
| 1 | 10 dặm / 5 phút = 120 mph | vượt vận tốc | vượt vận tốc |
| 2 | 10 dặm / 10 phút = 60 mph | không cờ | **vượt vận tốc** |
| 3 | 10 dặm / 6 phút = đúng 100 mph | không cờ (ngưỡng là "lớn hơn") | **vượt vận tốc** |
| 4 | 1 dặm / 1500 phút | chuyến quá dài | chuyến quá dài |
| 5 | 2 dặm / 30 phút, tổng tiền lệch 0,50 USD | tổng tiền không khớp | **chuyến quá dài**, **hết** lệch tổng tiền |

Kết quả 06/12/2026: `ut_stg_rule_thresholds_default` PASS, `ut_stg_rule_thresholds_changed` PASS.

Hai unit test của Fact (Vân, #30 và #37), cũng PASS ngày 06/12/2026:

| Unit test | Kiểm tra |
|---|---|
| `ut_fact_unknown_split` | Mã NULL → −2 Missing code; mã nguồn âm → −3 Unmapped code; mã dương lạ → dòng Unmapped code riêng (vendor, thanh toán, mã giá) hoặc −3 (khu vực); mã hợp lệ → SK của nó; không dòng nào −1 |
| `ut_fact_distance_group_bounds` | Đúng mốc 2 dặm và đúng mốc 5 dặm vào nhóm 2–5 miles; 5,00005 dặm vào Over 5; giá trị rất lớn (1e13) vẫn vào Over 5 |

Ba unit test cho #19, #27, #32 (Tuấn):

| Unit test | Kiểm tra |
|---|---|
| `ut_stg_null_and_negative_values` (#19, #27) | 10 chuyến: NULL ở từng giá trị bắt buộc (giờ đón, giờ trả, fare, total, quãng đường) → bật `is_required_value_missing` (DQ15); quãng đường âm → `is_distance_negative` (DQ16); số khách NULL, 0, âm → `is_passenger_missing` (DQ07). Mọi cờ là true/false, không NULL; mọi dòng có `is_valid_for_fact = false` đều có ít nhất một cờ EXCLUDE_FROM_FACT |
| `ut_stg_analysis_period_changed` (#32) | Giả lập seed `analysis_period` = 2024-02 .. 2024-02: đón 31/01 23:59 và 01/03 00:00 bật `is_pickup_out_of_period`; đón 01/02 00:00 và 29/02 23:59 không bật. Đổi kỳ không cần sửa SQL |
| `ut_fact_passenger_negative` (#27) | Số khách NULL, 0, −2 → `passengercount = 0`, nhóm NONE; 1 → 1 khách, nhóm 1; 3 → nhóm 2–4; 6 → nhóm 5+ |

### 3.4. Kịch bản kiểm thử trên kho tạm

Bốn script chạy trong container Mage trên một DuckDB tạm (không đụng kho thật, không gọi mạng; riêng `test_export_bi.py` đọc kho thật ở chế độ chỉ đọc). Mỗi script giả lập tình huống lỗi rồi kiểm tra hệ thống phản ứng đúng. Thoát mã 1 nếu có ca FAIL.

| Script | Mục | Tình huống chính | Kết quả 06/12/2026 |
|---|---|---|---|
| `tests/test_ingest_edge_cases.py` | #18, #24, #25, #26 | Tên file, tháng sai; lỗi sau INSERT trước commit (raw, log, metadata cùng không đổi); chuỗi SUCCESS → FAILED → retry; HEAD lỗi → `UNVERIFIED`; nguồn đổi → tải lại; CSV zone rỗng, sai header, trùng mã, thiếu file → giữ lookup cũ | **49/49 PASS** |
| `tests/test_dbt_scenarios.py` | #4, #34 | Nạp lại file với 0 dòng hợp lệ → Fact không còn dòng cũ; xóa file khỏi raw → Fact dọn theo; đủ 11 khóa ngoại; đổi tên zone 132 → SCD2 đóng/mở phiên bản đúng lúc, chuyến cũ giữ phiên bản cũ | **19/19 PASS** |
| `tests/test_export_bi.py` | #17, #21 | Lỗi khi xuất hoặc khi công bố file → `data/bi` giữ nguyên bộ cũ từng byte; tiến trình bị kill giữa chừng → lần chạy sau khôi phục; `--zip` đóng gói đúng bộ vừa xuất | **20/20 PASS** |
| `tests/test_project_config.py` (Tuấn) | #32, #35 | Đổi `analysis_period.csv` → bộ nạp đổi danh sách tháng, từ chối file và năm ngoài kỳ mới, không sửa code; file kỳ sai (2 dòng, không phải ngày 01, tháng 13, đầu sau cuối) → lỗi rõ ràng. Mapping sai kiểu, trùng cột, tên cột chứa ký tự lạ, thiếu cột hoặc khác kiểu so với bảng raw → lỗi trước khi nạp; file nguồn đổi tên `VendorID` → `vendor_code`: mapping cũ báo schema drift, sửa CSV là nạp được | **20/20 PASS** |

Lệnh chạy:
```powershell
docker compose exec -T mage python /home/src/tests/test_ingest_edge_cases.py
```
```powershell
docker compose exec -T mage python /home/src/tests/test_dbt_scenarios.py
```
```powershell
docker compose exec -T mage python /home/src/tests/test_export_bi.py
```
```powershell
docker compose exec -T mage python /home/src/tests/test_project_config.py
```

## 4. Kiểm thử âm tính

Kiểm tra bộ test có bắt được lỗi thật hay không, bằng cách cố ý tạo dữ liệu lỗi:

| Ngày | Tình huống cố ý tạo | Kỳ vọng | Kết quả |
|---|---|---|---|
| 18/11/2026 | Bản sao 2 tháng: nạp trùng 10 dòng file 2024-01, xóa 1 dòng file 2024-02 | `RAW-DUP-01`, `RAW-REC-03` FAIL, mã thoát 1 (lúc này chưa có `RAW-DUP-02`, kiểm tra đó được thêm ngày 04/12/2026 ở #33) | Đúng như kỳ vọng (`RAW-CMP-01` cũng FAIL vì bảng thử tạo bằng `CREATE TABLE AS` không giữ NOT NULL) |
| 04/12/2026 | File thử nạp trùng dòng 12 và 18, mất dòng 10 và 20 (số dòng, min, max, tổng không đổi) | Kiểm tra cũ (min/max/tổng) bỏ sót; `RAW-DUP-01` mới và `RAW-DUP-02` phát hiện | Kiểm tra cũ PASS (bỏ sót); `RAW-DUP-01`, `RAW-DUP-02` báo đúng file lỗi |
| 04/12/2026 | `DUCKDB_PATH` trỏ tới file không tồn tại | `PF-DB-CONNECT`, `SM-ALL` BLOCKED (bắt buộc), mã thoát 3 | Đúng như kỳ vọng |
| 04/12/2026 | Một tiến trình khác giữ khóa ghi file DuckDB | BLOCKED bắt buộc, mã thoát 3 | Đúng như kỳ vọng |
| 04/12/2026 | Không có Docker CLI, suite `static` | Chỉ `PF-COMPOSE-01` BLOCKED (không bắt buộc), mã thoát 2 | Đúng như kỳ vọng |
| 04/12/2026 | Block QA của pipeline nhận mã 0, 1, 2, 3, 5 | Dừng ở 1, 3, 5; chạy tiếp ở 0, 2 | Đúng như kỳ vọng |
| 04/12/2026 | Mart thử thiếu cột `zone` ở `mart_hourly_activity`; mart thử có `total_trips` kiểu HUGEINT | `OLAP-SCH-01` FAIL, chỉ đúng cột lỗi | Đúng như kỳ vọng |

## 5. Kết quả chạy

### Chạy lại ngày 16/12/2026 (kiểm tra tái lập)

Chạy lại toàn bộ trên cùng kho, không đổi code dbt, Mage hay QA: `dbt build --full-refresh` **151/151 PASS** (1.434 s); `qa full` **57 PASS, 0 FAIL, 1 NOT APPLICABLE**, cả 58 kiểm tra cùng trạng thái và cùng giá trị thực tế với lượt 06/12 (384 s); 4 script kịch bản lỗi **108/108 PASS**. Chỉ thời gian chạy và kích thước file kho khác (phụ thuộc máy), nên báo cáo giữ số liệu lượt 06/12 ở mục 5.0.

### 5.0. Sau #19, #27, #32, #35, #38 (cấu hình kỳ phân tích, mapping cột, cờ NULL và số khách âm), chạy trong container ngày 06/12/2026

| Lượt | Kết quả |
|---|---|
| `dbt build --full-refresh` (dựng lại Fact theo kỳ đọc từ seed và quy tắc số khách mới) | **151/151 PASS** (17 model, 3 seed, 1 snapshot, 7 unit test, 123 data test), 1.106 s |
| `e2e` (`dbt_select = dq_rules`: bộ nạp đọc kỳ và mapping từ CSV, tự kiểm mapping khớp bảng raw trước khi nạp) | 6/6 bước completed, 166 s; QA `all` 51 PASS, 0 FAIL (có `PF-CFG-01`), 6 NOT RUN vì pipeline mặc định tắt quét bảng lớn (`qa_large_scans = false`), 1 NOT APPLICABLE; lượt `qa full` bên dưới chạy đủ |
| `tests/test_project_config.py` (mục 3.4) | **20/20 PASS** |
| 2 script kịch bản của Vân chạy lại sau khi sửa bộ nạp | `test_ingest_edge_cases.py` 49/49, `test_dbt_scenarios.py` 19/19 PASS |
| `qa full` (log `run_20261206T144013Z.md`) | **57 PASS, 0 FAIL, 1 NOT APPLICABLE** (`PF-COMPOSE-01`), 58 kiểm tra, mã thoát 0, tổng 305 s |
| `.\tasks.ps1 profile 10_profile_duplicates.sql 2024-03` (#38) | Quét đúng file `yellow_tripdata_2024-03.parquet` (3.582.628 dòng), 0 dòng trùng; tháng `2024-13` bị từ chối trước khi mở kho |

- Số liệu không đổi: Fact 85.745.246 dòng, doanh thu 2.475.529.050,41 USD, 94.871.342 hành khách; staging 89.892.322 dòng, trong đó 85.745.246 dòng `is_valid_for_fact`.
- Rule mới DQ15 (thiếu giá trị bắt buộc) và DQ16 (quãng đường âm) đều **0 dòng**: dữ liệu 2024–2025 không có trường hợp này, nên Fact không đổi. Hai Rule có để chặn dữ liệu tương lai và để mọi dòng bị loại khỏi Fact đều có cờ giải thích lý do (`assert_fact_exclusion_matches_rules` PASS).
- DQ07 vẫn 16.364.542 dòng: raw không có số khách âm. Fact có 0 dòng `passengercount` âm; 14.181.248 chuyến thuộc nhóm NONE.
- Bảng `dq.dq_rule_violations` có 384 dòng (16 Rule × 24 tháng); seed `dq_rules` có 6 Rule EXCLUDE_FROM_FACT, 3 EXCLUDE_FROM_AVG, 7 FLAG_ONLY.
- `dds.dimdate` 763 dòng (01/01/2024–31/01/2026 và dòng Unknown), sinh từ seed `analysis_period` (`assert_analysis_period_valid` PASS).
- Lâu nhất trong `qa full`: `FACT-DUP-01` 102 s, `RAW-DUP-02` 88 s, `STG-VAL-01` 54 s.

### 5.1. Sau phần code của Vân (#4, #17, #18, #21, #24–#26, #30, #34, #37), chạy trong container ngày 06/12/2026

| Lượt | Kết quả |
|---|---|
| `dbt build --full-refresh` (dựng lại Fact theo khóa mới của #30) | **136/136 PASS**, 2.261 s |
| `e2e` (`dbt_select = dq_rules`: thử bộ nạp mới, QA bắt buộc, xuất Power BI) | 6/6 bước completed, 116 s; nạp raw bỏ qua 24 tháng đã nạp, kiểm tra nguồn `UNCHANGED`; QA `all` 50 PASS, 0 FAIL |
| 3 script kịch bản của Vân (mục 3.4) | 49/49, 19/19, 20/20 PASS |
| `qa full` (log `run_20261206T135315Z.md`) | **56 PASS, 0 FAIL, 1 NOT APPLICABLE** (`PF-COMPOSE-01`, vì chạy trong container), mã thoát 0, tổng 333 s |

- Số liệu không đổi: Fact 85.745.246 dòng, doanh thu 2.475.529.050,41 USD khớp ở 6 mục mart; 5 mart giữ nguyên số dòng; bảng thống kê Rule chỉ đổi DQ01 (562.182 → 0, vì vendor 6, 7 đã thuộc từ điển).
- #30 đúng trong kho: 13.525.377 chuyến Flex Fare có `ratecodesk = −2` (trước: 99); vendor 1, 2, 6, 7 mang tên theo từ điển TLC 2025; Fact có 0 dòng −1 (`FACT-REF-01`, `DIM-MAP-02` PASS).
- **Lưu ý vận hành:** đổi Dimension hoặc Rule không đổi batch nên Fact incremental không tự cập nhật; phải chạy `dbt build --full-refresh -s fact_taxi_trips+`. Chỉ chạy `e2e` thì Fact vẫn giữ khóa cũ mà không test nào báo lỗi (mã 99 vẫn có trong DimRateCode).
- Lâu nhất: `RAW-DUP-02` 98 s, `FACT-DUP-01` 94 s, `STG-VAL-01` 62 s. Trong `dbt build`, `mart_hourly_activity` (1.752 s) và `mart_trips_daily` (1.533 s) chậm hơn nhiều lần trước vì chạy cùng lúc với test `assert_speed_rule_consistent_across_layers` (1.433 s).

### 5.2. Sau phần mart của Vân (#6, #7, #12), chạy trong container

| Lượt | Kết quả |
|---|---|
| `e2e` (build lại kho) | 6/6 bước completed, 639 s |
| `dbt build` | **107/107 PASS** (16 model, 1 snapshot, 90 test), 515 s |
| `qa full` (log `run_20261204T112554Z.md`) | **56 PASS, 0 FAIL, 1 NOT APPLICABLE** (`PF-COMPOSE-01`, vì chạy trong container), mã thoát 0 |

- Số liệu xác nhận: Fact 85.745.246 dòng, doanh thu 2.475.529.050,41 USD khớp ở cả 6 mục mart; 5 mart đủ cột Power BI cần (`OLAP-SCH-01`).
- Số dòng mart sau khi Vân sửa: `mart_hourly_activity` 8.859.984 (trước: 242.110), `mart_trip_profile` 20.029 (trước: 5.264); 3 mart còn lại không đổi.
- Lượt `qa full` chạy 635 s, chậm vì Docker trên máy đang chạy song song một bộ Airflow chiếm nhiều CPU. Lâu nhất: `FACT-DUP-01` 248 s, `RAW-DUP-02` 142 s, `STG-VAL-01` 77 s.

### 5.3. Sau #5 và #33, chạy trên máy host

Lượt `qa full` ngày 04/12/2026 (log `docs/test_plans_and_logs/runs/run_20261204T041510Z.md`, chạy trên máy host vào kho 24 tháng):

| PASS | FAIL | BLOCKED | NOT RUN | NOT APPLICABLE | Kết quả chung | Mã thoát |
|---:|---:|---:|---:|---:|---|---:|
| 56 | 0 | 0 | 0 | 0 | **PASS** | 0 |

- Tổng thời gian các kiểm tra: khoảng 179 giây. Lâu nhất: `FACT-DUP-01` 76 s, `STG-VAL-01` 34 s, `RAW-DUP-02` 32 s, `FACT-REF-01` 10 s.
- Một số số liệu xác nhận: raw 89.892.322 dòng = staging; Fact 85.745.246 dòng, 0 khóa Unknown, 0 khóa mồ côi, 0 dòng trùng; 5 mart khớp tổng chuyến, hành khách, doanh thu của Fact.
- So với log 04/12 trước khi sửa (`run_20261204T032404Z`: 53 PASS, 1 NOT APPLICABLE): thêm 2 kiểm tra mới `RAW-DUP-02`, `FACT-DUP-01`; `PF-COMPOSE-01` từ NOT APPLICABLE thành PASS vì lượt này chạy trên máy host chứ không trong container.

