# Metadata

> Phần báo cáo "Metadata". Danh sách bảng, cột, kiểu dữ liệu và số dòng lấy trực tiếp từ `information_schema` của kho DuckDB ngày 06/12/2026 (24 tháng, sau phần mart #6, #7, #12, bảng Rule và phần #4, #18, #24–#26, #30, #34, #37 của Vân; Fact dựng lại bằng `--full-refresh`). Mô tả cột lấy từ `sql/ddl/`, các file `schema.yml` và SQL của dbt.
>
> Đã cập nhật theo #30 của Vân (nhãn hãng xe theo từ điển TLC 2025, tách nhãn Unknown thành −1 / −2 / −3) và #24 (thêm cột cho `control.source_file_meta`).

Kho có ba nhóm metadata:

| Nhóm | Trả lời câu hỏi | Ở đâu |
|---|---|---|
| **Metadata kỹ thuật (từ điển dữ liệu)** | Có những bảng, cột nào; kiểu gì; ý nghĩa; lấy từ đâu | Mục 1, 2 |
| **Metadata vận hành** | Dữ liệu được nạp khi nào, bao nhiêu dòng, thành công hay lỗi, từ phiên bản file nào | Mục 3 (`control.*`), mục 4 (cột audit) |
| **Metadata chất lượng** | Dữ liệu phải thỏa quy tắc nào, bao nhiêu dòng vi phạm | Mục 5 (`dq.*`) |

## 1. Tổng quan các tầng

| Tầng | Schema | Bảng / view | Loại | Số dòng | Grain (một dòng là) | Tạo bởi |
|---|---|---|---|---:|---|---|
| Source → Staging | `raw` | `yellow_tripdata` | table | 89.892.322 | một chuyến trong file nguồn | Mage (`load_trips_to_raw.py`) |
| | `raw` | `taxi_zone_lookup` | table | 265 | một khu vực | Mage (`export_zone_lookup.py`) |
| | `control` | `etl_control` | table | 28 | một lần nạp một file | Mage |
| | `control` | `source_file_meta` | table | 24 | một file nguồn TLC | Mage |
| | `control` | `analysis_period` | table (seed) | 1 | cấu hình kỳ phân tích | dbt seed (`dbt/seeds/analysis_period.csv`, #32) |
| | `control` | `raw_trip_column_mapping` | table (seed) | 20 | một cột của `raw.yellow_tripdata` | dbt seed (`dbt/seeds/raw_trip_column_mapping.csv`, #35) |
| | `stage` | `stg_yellow_taxi_trips` | view | 89.892.322 | một chuyến (không lọc) | dbt |
| | `stage` | `stg_taxi_zone_lookup` | view | 265 | một khu vực | dbt |
| | `snapshots` | `snap_taxi_zone_lookup` | table | 265 | một phiên bản của một khu vực | dbt snapshot (SCD2) |
| DDS | `dds` | 8 bảng `dim*` | table | 4 – 1.441 | một thành viên Dimension | dbt |
| | `dds` | `facttaxitrip` | table (incremental) | 85.745.246 | một chuyến hợp lệ | dbt |
| OLAP | `olap` | 5 bảng `mart_*` | table | 24 – 8.859.984 | xem mục 2.7 | dbt |
| Chất lượng | `dq` | `dq_rules` | table (seed) | 16 | một Rule | dbt seed (`dbt/seeds/dq_rules.csv`) |
| | `dq` | `dq_rule_violations` | table | 384 | một Rule × một tháng file nguồn | dbt |

Quy ước chung:
- **Tên cột:** tầng `raw`, `stage`, `olap`, `dq` dùng `snake_case`; tầng `dds` viết liền chữ thường (`pickupdatesk`, `totalamount`) theo thiết kế Star Schema ở mục 3.5 của báo cáo.
- **Khóa thay thế (SK):** số nguyên, ổn định giữa các lần build (không dùng số tự tăng), để Fact incremental không bị lệch khóa. Mọi Dimension có một dòng **Unknown với SK = −1**.
- **Tiền:** USD. **Quãng đường:** dặm (mile). **Thời gian:** giờ địa phương New York, không có múi giờ (`TIMESTAMP`), đúng như file TLC.

## 2. Từ điển dữ liệu

### 2.1. `raw.yellow_tripdata`

Dữ liệu nguồn nạp nguyên trạng, không làm sạch. DDL: `sql/ddl/02_create_raw.sql`. Cột nào lấy từ cột nào của file Parquet, kiểu gì, bắt buộc từ tháng nào được khai báo trong `control.raw_trip_column_mapping` (mục 3.4, #35), đúng bằng bảng dưới đây. Tên cột nguồn khớp không phân biệt hoa thường (`VendorID` → `vendor_id`).

| Cột | Kiểu | Cột trong file TLC | Ý nghĩa |
|---|---|---|---|
| `vendor_id` | INTEGER | `VendorID` | Mã nhà cung cấp thiết bị TPEP theo từ điển TLC 2025: 1, 2, 6, 7 |
| `tpep_pickup_datetime` | TIMESTAMP | `tpep_pickup_datetime` | Thời điểm bật đồng hồ (đón khách) |
| `tpep_dropoff_datetime` | TIMESTAMP | `tpep_dropoff_datetime` | Thời điểm tắt đồng hồ (trả khách) |
| `passenger_count` | BIGINT | `passenger_count` | Số hành khách, do tài xế nhập |
| `trip_distance` | DOUBLE | `trip_distance` | Quãng đường theo đồng hồ (dặm) |
| `ratecode_id` | BIGINT | `RatecodeID` | Mã giá cước cuối chuyến (1–6, 99) |
| `store_and_fwd_flag` | VARCHAR | `store_and_fwd_flag` | `Y`: chuyến lưu trên xe rồi gửi sau vì mất kết nối |
| `pu_location_id` | INTEGER | `PULocationID` | Mã Taxi Zone nơi đón |
| `do_location_id` | INTEGER | `DOLocationID` | Mã Taxi Zone nơi trả |
| `payment_type` | BIGINT | `payment_type` | Hình thức thanh toán (0 Flex Fare, 1 thẻ, 2 tiền mặt, 3 không thu, 4 tranh chấp, 5 không rõ, 6 hủy) |
| `fare_amount` | DOUBLE | `fare_amount` | Cước theo thời gian và quãng đường |
| `extra` | DOUBLE | `extra` | Phụ thu khác (giờ cao điểm, ban đêm…) |
| `mta_tax` | DOUBLE | `mta_tax` | Thuế MTA |
| `tip_amount` | DOUBLE | `tip_amount` | Tiền boa (chỉ ghi nhận khi trả thẻ) |
| `tolls_amount` | DOUBLE | `tolls_amount` | Phí cầu đường |
| `improvement_surcharge` | DOUBLE | `improvement_surcharge` | Phụ phí cải thiện |
| `total_amount` | DOUBLE | `total_amount` | Tổng tiền thu của khách (không gồm tiền boa tiền mặt) |
| `congestion_surcharge` | DOUBLE | `congestion_surcharge` | Phụ phí ùn tắc của bang New York |
| `airport_fee` | DOUBLE | `Airport_fee` | Phí đón tại sân bay LaGuardia, JFK |
| `cbd_congestion_fee` | DOUBLE | `cbd_congestion_fee` | Phí vào vùng thu phí ùn tắc Manhattan; chỉ có từ 01/2025 (NULL với 2024) |
| `source_file_name` | VARCHAR, NOT NULL | (audit) | Xem mục 4 |
| `source_row_number` | BIGINT | (audit) | Xem mục 4 |
| `batch_id` | BIGINT | (audit) | Xem mục 4 |
| `load_datetime` | TIMESTAMP, NOT NULL | (audit) | Xem mục 4 |

### 2.2. `raw.taxi_zone_lookup`

| Cột | Kiểu | Ý nghĩa |
|---|---|---|
| `location_id` | INTEGER | Mã khu vực 1–265 (264 Unknown, 265 Outside of NYC) |
| `borough` | VARCHAR | Quận: Manhattan, Brooklyn, Queens, Bronx, Staten Island, EWR, Unknown, N/A |
| `zone` | VARCHAR | Tên khu vực (có tên trùng: Corona; Governor's Island/Ellis Island/Liberty Island) |
| `service_zone` | VARCHAR | Vùng dịch vụ: Yellow Zone, Boro Zone, Airports, EWR, N/A |
| `source_file_name`, `batch_id`, `load_datetime` | | Cột audit (mục 4) |

### 2.3. `stage.stg_yellow_taxi_trips` (view)

Giữ **mọi cột** của `raw.yellow_tripdata` (`store_and_fwd_flag` được `upper(trim())`), không lọc dòng, thêm:

| Cột | Kiểu | Ý nghĩa / công thức |
|---|---|---|
| `source_month` | DATE | Tháng của file nguồn, lấy từ tên file (`yellow_tripdata_2024-03.parquet` → `2024-03-01`) |
| `trip_duration_minutes` | DOUBLE | `(dropoff − pickup)` tính bằng phút; âm nếu trả trước đón |
| `component_total_amount` | DOUBLE | `fare + extra + mta_tax + tip + tolls + improvement + congestion + airport + cbd` (phụ phí NULL coi là 0) |
| `is_*` (16 cờ) | BOOLEAN | Cờ chất lượng, luôn true/false (kể cả khi dữ liệu NULL, #19); mỗi cờ là một Rule DQ01–DQ16 (mục 5) |
| `is_valid_for_fact` | BOOLEAN | Điều kiện giữ dòng trong Fact = **không** vi phạm Rule `EXCLUDE_FROM_FACT` nào (DQ02, DQ04, DQ05, DQ10, DQ15, DQ16): trả sau đón, đón trong kỳ phân tích (hiện `[2024-01-01, 2026-01-01)`), `fare`, `total`, quãng đường không âm, không giá trị bắt buộc nào NULL |

### 2.4. `stage.stg_taxi_zone_lookup` và `snapshots.snap_taxi_zone_lookup`

`stg_taxi_zone_lookup`: các cột của `raw.taxi_zone_lookup` đã `trim()`, thêm `is_unknown_zone` (BOOLEAN, true với mã 264, 265).

`snap_taxi_zone_lookup` (SCD Type 2, `dbt/snapshots/snap_taxi_zone_lookup.yml`, chiến lược `check` trên `borough`, `zone`, `service_zone`): các cột của staging, thêm 4 cột do dbt quản lý:

| Cột | Kiểu | Ý nghĩa |
|---|---|---|
| `dbt_scd_id` | VARCHAR | Khóa duy nhất của một phiên bản |
| `dbt_updated_at` | TIMESTAMP | Thời điểm snapshot ghi nhận phiên bản |
| `dbt_valid_from` | TIMESTAMP | Bắt đầu hiệu lực (thời điểm chạy snapshot, không phải ngày TLC đổi khu vực) |
| `dbt_valid_to` | TIMESTAMP | Hết hiệu lực; NULL = phiên bản hiện hành (hiện cả 265 khu vực đều có 1 phiên bản hiện hành) |

### 2.5. Dimension (`dds`)

| Bảng | Số dòng | Khóa thay thế | Khóa tự nhiên | Cột thuộc tính |
|---|---:|---|---|---|
| `dimdate` | 763 | `datesk` INTEGER = `YYYYMMDD` | `fulldate` DATE | `day`, `dayofweek` (ISO: 1 = thứ Hai … 7 = Chủ nhật), `dayname`, `weekofyear`, `month`, `monthname`, `quarter`, `year` |
| `dimtime` | 1.441 | `timesk` INTEGER = `hour × 100 + minute` | (`hour`, `minute`) | `timeofday` (Morning 5–12h, Afternoon 12–17h, Evening 17–21h, Night), `timeslot` (`HH:00 - HH+1:00`) |
| `dimlocation` | 268 | `locationsk` BIGINT = `locationid × 100 + versionno` | (`locationid`, `versionno`) | `borough`, `zone`, `servicezone`, `versionno`, `validfrom`, `validto`, `iscurrent` (SCD Type 2), `isonmap` (có hình trên bản đồ, chỉ 1–263) |
| `dimvendor` | 7 | `vendorsk` = `vendorid` | `vendorid` | `vendorname` |
| `dimpaymenttype` | 9 | `paymenttypesk` = `paymenttypeid` | `paymenttypeid` | `paymenttypename` |
| `dimratecode` | 10 | `ratecodesk` = `ratecodeid` | `ratecodeid` | `ratecodename` |
| `dimpassengergroup` | 5 | `passengergroupsk` | `passengergroupcode` | `passengergroupname`, `minpassengers`, `maxpassengers` |
| `dimdistancegroup` | 4 | `distancegroupsk` | `distancegroupcode` | `distancegroupname`, `mindistance`, `maxdistance` DECIMAL(10,4), `mininclusive`, `maxinclusive` BOOLEAN (mốc có thuộc nhóm không) |

**Phạm vi và giá trị:**

| Bảng | Giá trị |
|---|---|
| `dimdate` | Mỗi ngày từ đầu kỳ phân tích tới hết tháng sau tháng cuối (`control.analysis_period`, #32): hiện 2024-01-01 đến 2026-01-31 (thêm tháng 01/2026 cho chuyến trả khách sang năm mới) + Unknown |
| `dimlocation` | 265 khu vực × 1 phiên bản + −1 Unknown (khóa mồ côi) + −2 Missing code (mã NULL) + −3 Unmapped code (mã không có trong lookup hoặc mã nguồn âm). 264, 265 có `isonmap = false`. Phiên bản đầu có `validfrom = 1900-01-01`, phiên bản hiện hành có `validto = 9999-12-31`; khoảng hiệu lực nửa mở `[validfrom, validto)` |
| `dimvendor` | 1 Creative Mobile Technologies · 2 Curb Mobility · 6 Myle Technologies · 7 Helix (từ điển TLC 2025, #30) · mã lạ không âm Unmapped code · −3 Unmapped code (mã nguồn âm) · −2 Missing code (NULL) · −1 Unknown |
| `dimpaymenttype` | 0 Flex Fare · 1 Credit card · 2 Cash · 3 No charge · 4 Dispute · 5 Unknown (theo TLC) · mã lạ không âm Unmapped code · −3 Unmapped code (mã nguồn âm) · −2 Missing code (NULL) · −1 Unknown |
| `dimratecode` | 1 Standard rate · 2 JFK · 3 Newark · 4 Nassau or Westchester · 5 Negotiated fare · 6 Group ride · 99 Unknown (theo TLC) · mã lạ không âm Unmapped code · −3 Unmapped code (mã nguồn âm) · −2 Missing code (NULL, 13.525.377 chuyến Flex Fare; trước #30 gộp vào 99) · −1 Unknown |
| `dimpassengergroup` | NONE (0 khách hoặc NULL) · SINGLE (1) · SMALL (2–4) · LARGE (5+) · UNK |
| `dimdistancegroup` | SHORT `[0, 2)` dặm · MEDIUM `[2, 5]` · LONG `(5, ∞)` · UNK. Cột `mininclusive`, `maxinclusive` cho biết mốc có thuộc nhóm không (#37): 2,00 thuộc MEDIUM, 5,00 thuộc MEDIUM, 5,01 thuộc LONG |

### 2.6. `dds.facttaxitrip`

Grain: **một chuyến hợp lệ** (`stg.is_valid_for_fact`). Nạp incremental `delete+insert` theo `sourcefilename`.

| Cột | Kiểu | Loại | Nguồn (staging) / ý nghĩa |
|---|---|---|---|
| `pickupdatesk`, `dropoffdatesk` | INTEGER | FK → `dimdate` | Ngày của `tpep_pickup_datetime` / `tpep_dropoff_datetime` |
| `pickuptimesk`, `dropofftimesk` | INTEGER | FK → `dimtime` | Giờ, phút đón / trả |
| `pickuplocationsk`, `dropofflocationsk` | BIGINT | FK → `dimlocation` | `pu_location_id` / `do_location_id`, phiên bản có hiệu lực tại thời điểm đón / trả; mã NULL → −2, mã không có trong lookup → −3 |
| `vendorsk` | INTEGER | FK → `dimvendor` | `vendor_id`; NULL → −2, mã âm → −3 |
| `paymenttypesk` | INTEGER | FK → `dimpaymenttype` | `payment_type`; NULL → −2, mã âm → −3 |
| `ratecodesk` | INTEGER | FK → `dimratecode` | `ratecode_id`; NULL (chuyến Flex Fare) → −2, mã âm → −3. Trước #30, NULL được gộp vào 99 |
| `passengergroupsk` | INTEGER | FK → `dimpassengergroup` | Nhóm của `CASE WHEN passenger_count > 0 THEN passenger_count ELSE 0 END` |
| `distancegroupsk` | INTEGER | FK → `dimdistancegroup` | Nhóm của `trip_distance` |
| `pickupdatetime`, `dropoffdatetime` | TIMESTAMP | Thuộc tính | Giữ thời điểm gốc |
| `totaltrips` | INTEGER | Measure | Luôn = 1 (đếm chuyến bằng phép cộng) |
| `passengercount` | BIGINT | Measure | `passenger_count` nếu > 0, ngược lại 0 (NULL, 0, số âm; #27) |
| `tripdistance` | DOUBLE | Measure | `trip_distance` (dặm) |
| `tripdurationminutes` | DOUBLE | Measure | `round(trip_duration_minutes, 2)` |
| `fareamount`, `extra`, `mtatax`, `tipamount`, `tollsamount`, `improvementsurcharge`, `congestionsurcharge`, `airportfee`, `cbdcongestionfee` | DOUBLE | Measure | Các khoản tiền; NULL coi là 0 (trừ `fareamount`) |
| `totalamount` | DOUBLE | Measure | `total_amount`: **doanh thu** của chuyến |
| `sourcefilename`, `sourcerownumber`, `batchid` | VARCHAR, BIGINT | Audit | Truy ngược về dòng nguồn (mục 4) |
| `loadedat` | TIMESTAMP WITH TIME ZONE | Audit | Thời điểm dòng được ghi vào Fact |

11 khóa ngoại đều NOT NULL. Ba dòng đặc biệt của Dimension (#30): **−1 Unknown** chỉ dành cho khóa mồ côi (Fact không tra được Dimension, QA `FACT-KEY-01` đòi 0 dòng); **−2 Missing code**: mã nguồn NULL; **−3 Unmapped code**: mã nguồn âm hoặc mã khu vực không có trong lookup. Mã lạ không âm của vendor, thanh toán, mã giá có dòng riêng mang nhãn Unmapped code.

### 2.7. OLAP mart (`olap`)

| Mart | Số dòng | Grain | Phục vụ |
|---|---:|---|---|
| `mart_trips_daily` | 1.411.379 | ngày đón × khu vực đón × hãng × thanh toán × mã giá | A1, A2, A3, A6, A8, B2, B3 |
| `mart_hourly_activity` | 8.859.984 | vai trò (`pickup`/`dropoff`) × ngày × giờ × khu vực × hãng | A4, A2 mức giờ, B5b |
| `mart_routes_monthly` | 823.930 | tháng × khu vực đón × khu vực trả | A7, B5 |
| `mart_trip_profile` | 20.029 | tháng × quận đón × nhóm khách × mã giá × nhóm cự ly × thanh toán | A5, B1, B3 |
| `mart_monthly_kpi` | 24 | tháng đón | B2, B3, B4 |

**Measure dùng chung** (macro `olap_trip_measures`, có ở 4 mart trừ `mart_hourly_activity`). Mọi measure đều **cộng dồn được**; các trung bình tính lại trong Power BI từ tổng và số chuyến hợp lệ tương ứng.

| Cột | Kiểu | Ý nghĩa |
|---|---|---|
| `total_trips` | BIGINT | Số chuyến |
| `total_passengers` | BIGINT | Tổng hành khách |
| `valid_passenger_trips` | BIGINT | Số chuyến có hành khách > 0 (mẫu số của trung bình khách/chuyến) |
| `total_distance` | DOUBLE | Tổng quãng đường (dặm) |
| `valid_distance_trips` | BIGINT | Số chuyến có quãng đường > 0 |
| `total_duration_minutes` | DOUBLE | Tổng thời lượng (phút) |
| `valid_duration_trips` | BIGINT | Số chuyến có thời lượng > 0 |
| `valid_speed_trips` | BIGINT | Số chuyến có vận tốc hợp lệ: quãng đường, thời lượng > 0 và vận tốc ≤ ngưỡng Rule DQ09 |
| `sum_trip_speed` | DOUBLE | Tổng vận tốc từng chuyến hợp lệ (mph); `AvgSpeed = sum_trip_speed / valid_speed_trips` |
| `valid_tip_rate_trips` | BIGINT | Số chuyến trả thẻ có cước > 0 |
| `sum_trip_tip_rate` | DOUBLE | Tổng tỷ lệ `tip / fare` của các chuyến đó |
| `credit_tip_amount`, `credit_fare_amount` | DOUBLE | Tổng tiền boa, tổng cước của chuyến trả thẻ; `AvgTipRate = credit_tip_amount / credit_fare_amount` |
| `fare_amount`, `extra`, `mta_tax`, `tip_amount`, `tolls_amount`, `improvement_surcharge`, `congestion_surcharge`, `airport_fee`, `cbd_congestion_fee` | DOUBLE | Tổng từng khoản tiền |
| `total_revenue` | DOUBLE | Tổng doanh thu (`sum(totalamount)`) |

**Cột phân tích riêng của từng mart:**

| Mart | Cột |
|---|---|
| `mart_trips_daily` | Ngày: `datesk`, `fulldate`, `year`, `quarter`, `month`, `monthname`, `weekofyear`, `day`, `dayofweek`, `dayname` · Khu vực đón: `locationsk`, `locationid`, `borough`, `zone`, `servicezone` · `vendorsk`, `vendorname` · `paymenttypesk`, `paymenttypename` · `ratecodesk`, `ratecodename` |
| `mart_hourly_activity` | `activity_role` (`pickup` / `dropoff`) · Ngày: `datesk`, `fulldate`, `year`, `month`, `monthname`, `dayofweek`, `dayname` · Giờ: `hour`, `timeofday`, `timeslot` · Khu vực (đón ở dòng `pickup`, trả ở dòng `dropoff`): `locationsk`, `locationid`, `borough`, `zone` · `vendorsk`, `vendorname` · Measure: chỉ `total_trips`, `total_passengers`, `total_revenue`. **Mỗi chuyến xuất hiện 2 lần (một mỗi vai trò): luôn lọc một vai trò trước khi cộng.** |
| `mart_routes_monthly` | `year`, `month` · Đón: `pickup_locationsk`, `pickup_locationid`, `pickup_borough`, `pickup_zone` · Trả: `dropoff_locationsk`, `dropoff_locationid`, `dropoff_borough`, `dropoff_zone` |
| `mart_trip_profile` | `year`, `month`, `pickup_borough` (#12) · `passengergroupsk`, `passengergroupcode`, `passengergroupname` · `ratecodesk`, `ratecodename` · `distancegroupsk`, `distancegroupcode`, `distancegroupname` · `paymenttypesk`, `paymenttypename` · Thêm 2 measure (#7): `valid_speed_distance` (dặm), `valid_speed_hours` (giờ), tổng quãng đường và thời lượng của đúng tập `valid_speed_trips`; vận tốc tổng thể B1 = `sum(valid_speed_distance) / sum(valid_speed_hours)` |
| `mart_monthly_kpi` | `month_start` (DATE, ngày đầu tháng), `year`, `month`, `monthname` · Trung bình tính sẵn: `avg_revenue_per_trip`, `avg_fare_per_trip`, `avg_surcharges_per_trip`, `avg_tip_per_trip`, `avg_distance_per_trip`, `avg_duration_minutes`, `avg_passengers_per_trip`, `avg_speed_mph`, `avg_tip_rate` · So sánh: `prev_month_trips`, `prev_month_revenue`, `trip_growth_mom`, `revenue_growth_mom` (so tháng trước), `same_month_ly_trips`, `same_month_ly_revenue`, `trip_growth_yoy`, `revenue_growth_yoy` (so cùng kỳ năm trước; NULL với tháng không có kỳ so sánh) |

Các cột trên là **hợp đồng cột** với Power BI: kiểm tra QA `OLAP-SCH-01` báo FAIL nếu mart thiếu cột nào hoặc có cột kiểu HUGEINT (Power BI không đọc được).

### 2.8. Bảng chất lượng (`dq`)

`dq.dq_rules`: xem mục 5.

`dq.dq_rule_violations`:

| Cột | Kiểu | Ý nghĩa |
|---|---|---|
| `rule_id`, `rule_name`, `flag_column`, `rule_type`, `threshold_value`, `threshold_unit` | | Thông tin Rule (từ `dq_rules`) kèm ngưỡng đang dùng |
| `source_month` | DATE | Tháng của file nguồn |
| `total_rows` | BIGINT | Số dòng staging của tháng |
| `violated_rows` | BIGINT | Số dòng vi phạm Rule |
| `violated_pct` | DOUBLE | `violated_rows / total_rows × 100` |
| `violated_rows_in_fact` | BIGINT | Dòng vi phạm nhưng vẫn vào Fact |
| `violated_rows_not_in_fact` | BIGINT | Dòng vi phạm và không vào Fact |
| `fact_rows` | BIGINT | Số dòng của tháng vào Fact |
| `built_at` | TIMESTAMP WITH TIME ZONE | Thời điểm tính thống kê |

## 3. Metadata vận hành (`control.*`)

### 3.1. `control.etl_control`: nhật ký nạp

Mỗi lần nạp một file (Zone Lookup hoặc một tháng chuyến đi) ghi **một dòng**, kể cả khi lỗi. Ghi bởi Mage (`mage/utils/duckdb_helpers.py`).

| Cột | Kiểu | Ý nghĩa |
|---|---|---|
| `control_id` | BIGINT, PK | Số thứ tự (sequence `control.etl_control_seq`) |
| `pipeline_name` | VARCHAR | `ingest_yellow_trips` hoặc `ingest_zone_lookup` |
| `batch_id` | BIGINT | Mã lô của lần nạp (dạng `YYYYMMDDHHMMSS`, xem mục 4) |
| `source_file_name` | VARCHAR | File được nạp |
| `last_extract_time` | TIMESTAMP | Thời điểm trích xuất dữ liệu nguồn |
| `rows_read` | BIGINT | Số dòng đọc từ file |
| `rows_loaded` | BIGINT | Số dòng ghi vào `raw` |
| `rows_rejected` | BIGINT | Số dòng bị từ chối (nạp nguyên trạng nên luôn 0 khi thành công) |
| `status` | VARCHAR | `SUCCESS` / `FAILED` |
| `error_message` | VARCHAR | Thông báo lỗi khi `FAILED` (vd schema drift: file thiếu cột bắt buộc) |
| `started_at`, `finished_at` | TIMESTAMP | Thời gian bắt đầu, kết thúc |

Dùng để: chọn tháng cần nạp (bỏ qua tháng đã `SUCCESS`), tính LSET (tháng cuối của dãy tháng liên tục đã nạp), đối chiếu số dòng (QA `RAW-REC-01`, `RAW-REC-02`, `RAW-REC-03`). Ngày 06/12/2026: 28 dòng, 28 `SUCCESS` (24 file chuyến đi, 4 lần nạp Zone Lookup).

### 3.2. `control.source_file_meta`: phiên bản file nguồn

Mỗi file TLC một dòng, cập nhật khi nạp thành công. Dùng để phát hiện TLC phát hành lại file: mỗi lượt chạy gửi `HEAD` lên TLC và so với bản đã ghi.

| Cột | Kiểu | Ý nghĩa |
|---|---|---|
| `source_file_name` | VARCHAR, PK | Tên file |
| `etag` | VARCHAR | ETag do máy chủ TLC trả về |
| `content_length` | BIGINT | Kích thước file (byte) |
| `last_modified` | VARCHAR | Header `Last-Modified` của TLC |
| `batch_id` | BIGINT | Lần nạp ứng với phiên bản này (NULL nếu chỉ ghi mốc ban đầu) |
| `recorded_at` | TIMESTAMP | Thời điểm ghi nhận |
| `evidence` | VARCHAR | Căn cứ của phiên bản (#24): `DOWNLOAD` (header của chính lượt tải), `LOCAL_FILE` (nạp từ file có sẵn, chỉ biết kích thước), `HEAD_SIZE_MATCH` (mốc ban đầu: kích thước file local bằng `Content-Length`) |
| `local_size` | BIGINT | Kích thước file đã nạp (byte) |
| `last_check_status` | VARCHAR | Kết quả kiểm tra nguồn gần nhất: `CHANGED`, `UNCHANGED`, `UNVERIFIED` (HEAD lỗi, chưa xác minh được, **không** có nghĩa là không đổi) |
| `last_checked_at` | TIMESTAMP | Thời điểm kiểm tra nguồn gần nhất |

Ngày 06/12/2026: 24 file đều `last_check_status = UNCHANGED`; `evidence` và `local_size` còn NULL vì 24 file được nạp trước khi có #24, hai cột này chỉ được ghi ở lần nạp sau.

### 3.3. `control.analysis_period`: kỳ phân tích (#32)

Một dòng, nạp từ `dbt/seeds/analysis_period.csv`. Đây là **nơi duy nhất** khai báo kỳ phân tích: bộ nạp raw (tháng được nạp, kiểm tên file), staging (Rule DQ02, `is_valid_for_fact`), `dim_date`, runner QA, `data/download_raw.ps1` và truy vấn profiling 02, 09, 10 đều đọc từ đây (bộ nạp, QA và script tải đọc thẳng file CSV vì chạy trước dbt).

| Cột | Kiểu | Ý nghĩa |
|---|---|---|
| `start_month` | DATE | Tháng đầu của kỳ (ngày 01), được tính. Hiện `2024-01-01` |
| `end_month` | DATE | Tháng cuối của kỳ (ngày 01), được tính. Hiện `2025-12-01` |
| `description` | VARCHAR | Ghi chú |

### 3.4. `control.raw_trip_column_mapping`: mapping cột nguồn (#35)

Một dòng cho mỗi cột nghiệp vụ của `raw.yellow_tripdata` (20 dòng), nạp từ `dbt/seeds/raw_trip_column_mapping.csv`. Bộ nạp raw dựng câu `INSERT ... SELECT CAST(...)` từ file này thay vì danh sách viết trong code Python.

| Cột | Kiểu | Ý nghĩa |
|---|---|---|
| `target_column` | VARCHAR, duy nhất | Cột trong `raw.yellow_tripdata` |
| `source_column` | VARCHAR | Tên cột trong file Parquet TLC (so khớp không phân biệt hoa thường) |
| `data_type` | VARCHAR | Kiểu DuckDB khi `CAST`: INTEGER, BIGINT, DOUBLE, TIMESTAMP, VARCHAR |
| `required_from_month` | DATE | NULL: cột luôn bắt buộc. Có giá trị: file của các tháng trước được thiếu cột (nạp NULL). Hiện chỉ `cbd_congestion_fee` = `2025-01-01` |
| `description` | VARCHAR | Ý nghĩa cột |

Mapping phải khớp đúng các cột của bảng raw (DDL): bộ nạp tự kiểm trước khi nạp, test dbt `assert_raw_mapping_matches_raw_table` và kiểm tra QA `PF-CFG-01` cũng kiểm.

### 3.5. Metadata vận hành ngoài kho

| File | Nội dung |
|---|---|
| `data/bi/_manifest.json` | Thời điểm xuất Parquet cho Power BI, số dòng và kích thước từng bảng (ghi bởi `powerbi/scripts/export_bi.py`). Card "Data as of" (tùy chọn, phần Power BI của Khoa) đọc file này qua `powerbi/queries/DataFreshness.pq` |
| `data/warehouse/alerts/pipeline_alerts.jsonl` | Mỗi lần một block pipeline lỗi (sau khi hết retry) ghi một dòng JSON |
| `docs/test_plans_and_logs/runs/run_*.json`, `.md` | Kết quả từng lượt QA: trạng thái, kỳ vọng, giá trị thực tế, thời gian của từng kiểm tra |
| `dbt/target/run_results.json` | Kết quả lượt `dbt build` gần nhất: trạng thái, thời gian từng model, test |

## 4. Cột audit

Cột audit cho phép **truy ngược** mọi dòng Fact về đúng dòng trong file nguồn và lần nạp đã tạo ra nó.

| Cột (raw / stage) | Cột (Fact) | Kiểu | Sinh ra ở đâu | Ý nghĩa |
|---|---|---|---|---|
| `source_file_name` | `sourcefilename` | VARCHAR, NOT NULL | Mage khi nạp | Tên file nguồn, vd `yellow_tripdata_2024-01.parquet`. Là khóa của Fact incremental (`delete+insert` theo file) |
| `source_row_number` | `sourcerownumber` | BIGINT | Mage: `file_row_number + 1` | Thứ tự dòng trong file Parquet, từ 1. Mỗi file phải đúng 1..N (QA `RAW-DUP-01/02`, `FACT-DUP-01`) |
| `batch_id` | `batchid` | BIGINT | Mage | Mã lô `YYYYMMDDHHMMSS`, luôn lớn hơn mọi lô trước. Fact incremental chỉ lấy dòng có `batch_id` mới hơn lô lớn nhất đã có |
| `load_datetime` | – | TIMESTAMP, NOT NULL | Mặc định `current_timestamp` | Thời điểm dòng được ghi vào `raw` |
| – | `loadedat` | TIMESTAMP WITH TIME ZONE | dbt | Thời điểm dòng được ghi vào Fact |

Ví dụ truy ngược một chuyến trong Fact về file nguồn:
```sql
select r.*
from dds.facttaxitrip f
join raw.yellow_tripdata r
  on r.source_file_name = f.sourcefilename and r.source_row_number = f.sourcerownumber
limit 1;
```

## 5. Danh mục Rule chất lượng (`dq.dq_rules`)

Nguồn: `dbt/seeds/dq_rules.csv`, được `dbt build` nạp vào bảng `dq.dq_rules`. SQL đọc ngưỡng từ bảng này bằng macro `dq_threshold()` (xem `docs/guides/staging.md`).

| Cột | Kiểu | Ý nghĩa |
|---|---|---|
| `rule_id` | VARCHAR, khóa | Mã Rule `DQ01`–`DQ16` |
| `rule_name` | VARCHAR | Tên Rule |
| `flag_column` | VARCHAR, duy nhất | Cờ tương ứng trong `stg_yellow_taxi_trips` |
| `rule_type` | VARCHAR | `EXCLUDE_FROM_FACT` (loại khỏi Fact), `EXCLUDE_FROM_AVG` (giữ trong Fact, loại khỏi trung bình), `FLAG_ONLY` (chỉ gắn cờ) |
| `threshold_value` | DOUBLE | Ngưỡng (NULL nếu Rule không có ngưỡng) |
| `threshold_unit` | VARCHAR | Đơn vị của ngưỡng |
| `description` | VARCHAR | Mô tả điều kiện vi phạm |

**Danh mục và số dòng vi phạm** (24 tháng, từ `dq.dq_rule_violations`, ngày 06/12/2026; không đổi so với trước #30, trừ DQ01):

| Rule | Tên | Cờ | Xử lý | Ngưỡng | Vi phạm | Còn trong Fact | Không vào Fact |
|---|---|---|---|---|---:|---:|---:|
| DQ01 | Vendor ngoài từ điển | `is_vendor_unknown` | FLAG_ONLY | | 0 | 0 | 0 |
| DQ02 | Giờ đón ngoài kỳ phân tích (`control.analysis_period`) | `is_pickup_out_of_period` | EXCLUDE_FROM_FACT | | 59 | 0 | 59 |
| DQ03 | Giờ đón khác tháng của file | `is_pickup_outside_source_month` | FLAG_ONLY | | 634 | 570 | 64 |
| DQ04 | Giờ trả trước giờ đón | `is_dropoff_before_pickup` | EXCLUDE_FROM_FACT | | 3.810 | 0 | 3.810 |
| DQ05 | Thời lượng bằng 0 | `is_zero_duration` | EXCLUDE_FROM_FACT | | 556.004 | 0 | 556.004 |
| DQ06 | Chuyến quá dài | `is_duration_over_24h` | FLAG_ONLY | 1440 phút | 582 | 570 | 12 |
| DQ07 | Thiếu hoặc sai số hành khách (NULL, 0, âm; #27) | `is_passenger_missing` | EXCLUDE_FROM_AVG | | 16.364.542 | 14.181.248 | 2.183.294 |
| DQ08 | Quãng đường không dương | `is_distance_non_positive` | EXCLUDE_FROM_AVG | | 2.179.263 | 1.849.158 | 330.105 |
| DQ09 | Vận tốc vượt ngưỡng | `is_speed_over_100mph` | EXCLUDE_FROM_AVG | 100 mph | 24.361 | 23.637 | 724 |
| DQ10 | Tiền âm | `is_negative_amount` | EXCLUDE_FROM_FACT | | 3.587.479 | 0 | 3.587.479 |
| DQ11 | Thiếu phụ phí | `is_surcharge_missing` | FLAG_ONLY | | 15.703.126 | 13.525.377 | 2.177.749 |
| DQ12 | Tổng tiền không khớp | `is_total_mismatch` | FLAG_ONLY | 0,01 USD | 384.360 | 105.770 | 278.590 |
| DQ13 | Khu vực không xác định | `is_location_unknown` | FLAG_ONLY | | 797.317 | 752.779 | 44.538 |
| DQ14 | Flex Fare | `is_flex_fare` | FLAG_ONLY | | 15.703.126 | 13.525.377 | 2.177.749 |
| DQ15 | Thiếu giá trị bắt buộc (giờ đón, giờ trả, fare, total, quãng đường NULL; #19) | `is_required_value_missing` | EXCLUDE_FROM_FACT | | 0 | 0 | 0 |
| DQ16 | Quãng đường âm (#19) | `is_distance_negative` | EXCLUDE_FROM_FACT | | 0 | 0 | 0 |

Một dòng có thể vi phạm nhiều Rule. Cột "Không vào Fact" của Rule `FLAG_ONLY`/`EXCLUDE_FROM_AVG` là số dòng bị loại vì vi phạm **Rule khác** thuộc loại `EXCLUDE_FROM_FACT` (vd DQ13: 44.538 dòng khu vực không xác định bị loại vì vi phạm Rule khác). Trước #30, DQ01 tính cả vendor 6, 7 (562.182 dòng: 26.051 của vendor 6, 536.131 của vendor 7); nay 6, 7 thuộc từ điển TLC 2025 nên DQ01 = 0. Toàn bộ 536.131 chuyến của vendor 7 (Helix) có thời lượng bằng 0 nên bị loại theo DQ05, vì vậy Fact không có chuyến nào của Helix.

**Kiểm soát danh mục Rule** (dbt test): mỗi cờ có đúng một Rule (`assert_dq_rules_match_flags`); Rule có ngưỡng phải có giá trị dương (`assert_dq_rules_thresholds_present`); ngưỡng vận tốc khớp giữa staging và mart (`assert_speed_rule_consistent_across_layers`); đổi ngưỡng thì cờ đổi theo (unit test `ut_stg_rule_thresholds_*`); danh sách Rule `EXCLUDE_FROM_FACT` trong seed trùng đúng các cờ staging dùng để tính `is_valid_for_fact` (`assert_fact_exclusion_matches_rules`); dữ liệu NULL và số âm vào đúng cờ (unit test `ut_stg_null_and_negative_values`, `ut_fact_passenger_negative`); đổi kỳ phân tích thì cờ DQ02 đổi theo (unit test `ut_stg_analysis_period_changed`).

## 6. Cách tra cứu metadata trong kho

```powershell
# Danh sách bảng và số cột
.\tasks.ps1 sql "select table_schema, table_name, table_type, count(*) so_cot from information_schema.columns join information_schema.tables using (table_schema, table_name) where table_schema in ('raw','control','stage','snapshots','dds','olap','dq') group by all order by 1, 2"
```

```powershell
# Cột và kiểu của một bảng
.\tasks.ps1 sql "select column_name, data_type, is_nullable from information_schema.columns where table_schema = 'dds' and table_name = 'facttaxitrip' order by ordinal_position"
```

```powershell
# Nhật ký nạp gần nhất
.\tasks.ps1 sql "select control_id, pipeline_name, source_file_name, rows_loaded, status, finished_at from control.etl_control order by control_id desc limit 5"
```

```powershell
# Danh mục Rule và ngưỡng đang dùng
.\tasks.ps1 sql "select rule_id, rule_name, rule_type, threshold_value, threshold_unit from dq.dq_rules order by rule_id"
```
