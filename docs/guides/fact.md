# Fact (DDS)

Tài liệu này mô tả chi tiết thiết kế, quy tắc làm sạch dữ liệu, quy trình ETL và kịch bản kiểm thử nghiệm thu cho bảng dữ kiện trung tâm **`dds.facttaxitrip`** của Star Schema, build bằng dbt-duckdb trên cùng file DuckDB với Mage (`data/warehouse/nyc_taxi.duckdb`).

- **Nguồn dữ liệu:** view `stage.stg_yellow_taxi_trips` kết hợp 8 bảng Dimension trong `dds` (xem [dimension.md](dimension.md)).
- **Căn cứ thiết kế:** mục 3 của báo cáo (Phân tích và thiết kế DDS).
- **Đích đến:** model dbt `dbt/models/dds/facts/fact_taxi_trips.sql` → `dds.facttaxitrip`.

---

## 0. Chạy và cơ chế nạp

| Mục | Giá trị |
| :--- | :--- |
| Model | `dbt/models/dds/facts/fact_taxi_trips.sql` → bảng `dds.facttaxitrip` |
| Nguồn | `ref('stg_yellow_taxi_trips')` (view staging) + 8 Dimension qua `ref()` |
| Điều kiện giữ dòng | `stg.is_valid_for_fact` (định nghĩa một chỗ trong staging, xem [staging.md](staging.md)) |
| Materialization | `incremental`, `incremental_strategy='delete+insert'`, `unique_key='sourcefilename'` |
| Lọc incremental | `stg.batch_id > max(batchid)` đã có trong Fact |

**Cơ chế nạp:**
- Lần đầu (hoặc `--full-refresh`): tạo bảng từ toàn bộ staging hợp lệ.
- Lần sau: chỉ lấy dòng có `batch_id` mới hơn batch lớn nhất trong Fact. Với các file trong lô mới, dbt **xóa mọi dòng Fact của file đó** rồi chèn lại. Nhờ vậy:
  - không có dữ liệu mới → không thay đổi gì (chạy 0,3 s);
  - nạp thêm file mới → chỉ chèn file đó;
  - **nạp lại một file đã có** (Mage thay dòng raw của file bằng batch mới) → dòng Fact cũ của file bị thay, **không trùng**.
- **Fact thay đúng tập dòng của file nạp lại, kể cả tập rỗng (#4):** trước mỗi lần chạy incremental, `pre_hook` xóa mọi dòng Fact mà cặp `(sourcefilename, batchid)` không còn trong `raw.yellow_tripdata`. Bao gồm cả hai trường hợp:
  - file bị xóa hẳn khỏi `raw`;
  - file được nạp lại với batch mới nhưng **0 dòng hợp lệ**. delete+insert chỉ xóa file có dòng mới, nên trước đây dòng cũ của file này còn sót trong Fact.
- Nhóm cự ly (#37): Fact tra theo cận dưới của từng nhóm, đọc cột `mininclusive` của `dim_distance_group`. Nhóm có cận dưới mở (LONG: `> 5`) dùng `nextafter(5, +infinity)`. Vì vậy:
  - 5 → MEDIUM;
  - 5,00005 → LONG (không rơi vào khe 5–5,0001).
  Mốc trên của nhóm cuối là `+infinity`, nên mọi giá trị > 5 đều vào LONG (không dùng `OR ... IS NULL`, vì điều kiện đó làm DuckDB không đẩy được bộ lọc `batch_id` xuống trước join, bước Fact chậm từ ~1 s lên ~50 s).

```powershell
.\tasks.ps1 dbt-build dds                       # build 8 Dimension + Fact + test
.\tasks.ps1 dbt-build fact_taxi_trips           # chỉ Fact (incremental) + test
docker compose exec -T -w /home/src/dbt mage dbt build --select fact_taxi_trips --full-refresh --profiles-dir .
```

**Test** (`dbt/models/dds/facts/schema.yml`, `dbt/tests/facts/`): `not_null` và `relationships` cho **đủ 11 khóa SK** (#34: thêm `pickuptimesk`, `dropofftimesk`, `passengergroupsk`, `distancegroupsk`); unit test `ut_fact_distance_group_bounds` (mốc 0 / 1,99 / 2 / 4,99 / 5 / 5,00005 / 5,0001 / 100) và `ut_fact_unknown_split`; `assert_fact_matches_staging` so số dòng Fact theo từng file với số dòng staging có `is_valid_for_fact` (bắt nạp trùng, mất dòng do join, file thiếu hoặc thừa).

**Kịch bản end-to-end** `tests/test_dbt_scenarios.py` chạy trên một DuckDB tạm, không đụng kho thật. Lệnh chạy: `docker compose exec -T mage python /home/src/tests/test_dbt_scenarios.py`. Kịch bản #4:
1. Nạp lại file A với 0 dòng hợp lệ → Fact không còn dòng nào của A.
2. Nạp lại A với 1 dòng → Fact có đúng 1 dòng, mang batch mới.
3. Chạy lại lần nữa → không đổi.
4. Xóa file B khỏi raw → Fact không còn B.

Kịch bản #34 (đổi zone SCD2): xem `dimension.md`.

**Kết quả 18/11/2026 trên 24 tháng (2024-01 → 2025-12):**

| Chỉ số | Giá trị |
| :--- | ---: |
| Dòng staging | 89.892.322 |
| Dòng Fact (`is_valid_for_fact`) | **85.745.246 (95,39%)** |
| Build đầy đủ | 94–137 s (bộ nhớ container < 1 GB sau build); 116 s sau khi thêm SCD2 cho Location |
| Incremental, không có dữ liệu mới | 0,3 s |
| Incremental sau khi nạp lại file 2024-01 | 7 s, tổng dòng không đổi, file 2024-01 mang batch mới |
| Test Fact | 18/18 PASS |

Khóa Unknown (`-1`) trong Fact: **0 dòng ở mọi khóa**. Hai trường hợp đặc biệt được xử lý trong Dimension:
- 759 chuyến đón cuối 2025 nhưng trả khách trong 01/2026 (muộn nhất 05/01/2026): `DimDate` kéo dài tới 2026-01-31 nên `DropoffDateSK` vẫn có ngày.
- 14.181.248 chuyến có `passenger_count` NULL (13,53 triệu, chủ yếu Flex Fare) hoặc 0 (0,66 triệu): gán nhóm `NONE` (`PassengerGroupSK = 0`), Fact join bằng `CASE WHEN passenger_count > 0 THEN passenger_count ELSE 0 END`.

Lưu ý Power BI: `DimDate` có tháng 01/2026 nhưng không có chuyến nào **đón** trong tháng đó; lọc theo `PickupDateSK` sẽ không thấy dữ liệu 2026.

---

## 1. Đặc tả Bảng dữ kiện (Fact Table Specification)

### 1.1. Grain (Độ mịn / Hạt của dữ kiện)
Mỗi dòng trong bảng `dds.facttaxitrip` biểu diễn **một chuyến đi taxi đơn lẻ đã hoàn thành** được ghi nhận trên hệ thống đồng hồ tính cước của xe Yellow Taxi.

### 1.2. Danh sách Khóa ngoại (11 Foreign Keys tới 8 Dimension)
Toàn bộ khóa ngoại tham chiếu đến Surrogate Key của 8 bảng Dimension (trong dbt: SK ổn định sinh từ khóa tự nhiên). Cơ chế ETL sử dụng `LEFT JOIN` nên không mất chuyến nào khi thiếu mã. Với khu vực, hãng xe, thanh toán và mã giá (#30): mã NULL về `-2` (Missing code); mã âm, hoặc mã khu vực không có trong lookup, về `-3` (Unmapped code); mã lạ không âm của hãng xe, thanh toán, mã giá có dòng Unmapped code riêng trong Dimension. `-1` (Unknown) chỉ dành cho khóa mồ côi, hiện có 0 dòng.

| Tên cột Foreign Key | Kiểu | Bảng Dimension tham chiếu | Khóa tự nhiên nguồn | Ghi chú nghiệp vụ |
| :--- | :--- | :--- | :--- | :--- |
| `PickupDateSK` | INT | `dds.DimDate(DateSK)` | `tpep_pickup_datetime::date` | Ngày đón khách |
| `DropoffDateSK` | INT | `dds.DimDate(DateSK)` | `tpep_dropoff_datetime::date` | Ngày trả khách |
| `PickupTimeSK` | INT | `dds.DimTime(TimeSK)` | `pickup (hour, minute)` | Khung giờ đón khách |
| `DropoffTimeSK` | INT | `dds.DimTime(TimeSK)` | `dropoff (hour, minute)` | Khung giờ trả khách |
| `PickupLocationSK` | INT | `dds.DimLocation(LocationSK)` | `pu_location_id` + giờ đón trong `[ValidFrom, ValidTo)` (SCD2) | Điểm đón (Taxi Zone) |
| `DropoffLocationSK`| INT | `dds.DimLocation(LocationSK)` | `do_location_id` + giờ trả trong `[ValidFrom, ValidTo)` (SCD2) | Điểm trả (Taxi Zone) |
| `VendorSK` | INT | `dds.DimVendor(VendorSK)` | `vendor_id` | Hãng xe: Creative Mobile Technologies, Curb Mobility, Myle Technologies, Helix (Helix không có chuyến nào trong Fact) |
| `PaymentTypeSK` | INT | `dds.DimPaymentType(PaymentTypeSK)` | `payment_type` | Thẻ tín dụng, tiền mặt,... |
| `RateCodeSK` | INT | `dds.DimRateCode(RateCodeSK)` | `ratecode_id` (NULL → `-2` Missing code; mã âm → `-3` Unmapped code) | Tiêu chuẩn, JFK, Newark,... |
| `PassengerGroupSK`| INT | `dds.DimPassengerGroup(PassengerGroupSK)` | `CASE WHEN passenger_count > 0 THEN passenger_count ELSE 0 END` | Không ghi nhận (0/NULL/âm), 1 người, 2-4 người, 5+ |
| `DistanceGroupSK` | INT | `dds.DimDistanceGroup(DistanceGroupSK)` | `trip_distance` | <2mi, 2-5mi, >5mi |

### 1.3. Base Measures vật lý (Lưu trực tiếp trong Fact - Additive Measures)
Theo mục 3.4 của báo cáo, Fact lưu 14 measures cơ sở có thể cộng dồn theo mọi chiều phân tích:

| Tên cột Measure | Kiểu | Ý nghĩa nghiệp vụ |
| :--- | :--- | :--- |
| `TotalTrips` | INT | Luôn bằng `1` cho mỗi bản ghi hợp lệ. Dùng `SUM(TotalTrips)` để đếm tổng số chuyến. |
| `PassengerCount` | INT | Số lượng hành khách ghi nhận trên xe. |
| `TripDistance` | DOUBLE | Quãng đường di chuyển (dặm - miles). |
| `TripDurationMinutes` | DOUBLE | Thời lượng chuyến đi tính bằng phút: `(DropoffDateTime - PickupDateTime)`. |
| `FareAmount` | DOUBLE | Tiền cước chính tính theo đồng hồ. |
| `Extra` | DOUBLE | Phụ phí giờ cao điểm, ban đêm; mức hay gặp là $2.50 và $1.00, có dòng cao hơn vì gộp thêm phụ phí khác. |
| `MTATax` | DOUBLE | Thuế/phí MTA ($0.50). |
| `TipAmount` | DOUBLE | Tiền boa ghi nhận (chủ yếu từ thanh toán thẻ tín dụng). |
| `TollsAmount` | DOUBLE | Tiền phí cầu đường, hầm qua trạm thu phí. |
| `ImprovementSurcharge` | DOUBLE | Phí cải thiện hạ tầng và dịch vụ taxi. |
| `CongestionSurcharge` | DOUBLE | Phụ phí chống ùn tắc giao thông Manhattan ($2.50). |
| `AirportFee` | DOUBLE | Phụ phí sân bay ($1.75), chủ yếu thu ở chuyến đón tại JFK, LaGuardia. |
| `CBDCongestionFee` | DOUBLE | Phí ùn tắc khu vực trung tâm Manhattan (áp dụng từ 2025). |
| `TotalAmount` | DOUBLE | Tổng số tiền thanh toán thực tế của hành khách. |

### 1.4. Audit & Lineage Metadata (Kiểm toán & Nguồn gốc dữ liệu)
Bảng Fact được trang bị 4 cột metadata kỹ thuật chuẩn Kimball để phục vụ **nạp gia tăng (Incremental Load)**, theo dõi nguồn gốc dữ liệu (Data Lineage) và kiểm toán hệ thống:

| Tên cột Metadata | Kiểu | Ý nghĩa kỹ thuật |
| :--- | :--- | :--- |
| `SourceFileName` | VARCHAR(200) | Tên file Parquet nguồn gốc (ví dụ: `yellow_tripdata_2025-01.parquet`). |
| `SourceRowNumber` | BIGINT | Thứ tự dòng trong file Parquet gốc (Lineage tracking). |
| `BatchID` | BIGINT | Mã phiên nạp (Batch ID) từ pipeline Mage / Staging. |
| `LoadedAt` | TIMESTAMP | Thời điểm bản ghi được nạp vào Fact (Watermark). |

### 1.5. Semantic Measures (Được tính toán động trên BI / OLAP - Không lưu vật lý)
Theo mục 3.4 của báo cáo, các measures phái sinh sau được định nghĩa bằng công thức động (DAX / SQL aggregations) để tối ưu dung lượng và tránh sai sót khi tổng hợp nhiều chiều:
- **`AvgRevenuePerTrip`** = `SUM(TotalAmount) / SUM(TotalTrips)`
- Ba trung bình sau chia cho **số chuyến có giá trị hợp lệ (> 0)**, không chia cho tổng số chuyến, để chuyến thiếu số khách hoặc 0 dặm không kéo thấp kết quả:
  - **`AvgPassengersPerTrip`** = `SUM(PassengerCount) / (số chuyến có PassengerCount > 0)`. Trong mart: `sum(total_passengers) / sum(valid_passenger_trips)`.
  - **`AvgDistancePerTrip`** = `SUM(TripDistance) / (số chuyến có TripDistance > 0)`. Trong mart: `sum(total_distance) / sum(valid_distance_trips)`.
  - **`AvgTripDuration`** = `SUM(TripDurationMinutes) / (số chuyến có TripDurationMinutes > 0)`. Trong mart: `sum(total_duration_minutes) / sum(valid_duration_trips)`.
- **Vận tốc (#31): tử số và mẫu số phải lấy trên cùng một tập chuyến.** Tập đó gồm các chuyến có vận tốc hợp lệ: quãng đường > 0, thời lượng > 0, vận tốc ≤ ngưỡng DQ09 (100 mph). Có hai cách đọc, đặt tên khác nhau để không lẫn:
  - **`AvgSpeed`**: trung bình vận tốc **từng chuyến** (khác `AvgSpeed` ở mục 3.4 của báo cáo, vốn là vận tốc tổng thể bên dưới), `= SUM(SumTripSpeed) / SUM(ValidSpeedTrips)`. Trong mart: `sum(sum_trip_speed) / sum(valid_speed_trips)`.
  - **`OverallSpeed`**: vận tốc **tổng thể** của câu B1 (mục 3.4 của báo cáo gọi là `AvgSpeed`), `= tổng dặm / tổng giờ`, tính trên đúng tập chuyến hợp lệ ở trên. Trong mart: `sum(valid_speed_distance) / sum(valid_speed_hours)`, chỉ có ở `mart_trip_profile`.
  - **Không** dùng `SUM(TripDistance) / SUM(TripDurationMinutes)` của mọi chuyến: tử và mẫu khác tập, nên chuyến 0 dặm hoặc thời lượng lỗi làm lệch kết quả.
- **`AvgTipRate`** (#31): tỷ lệ boa tổng thể của câu B1 (mục 3.4 của báo cáo), `= SUM(TipAmount) / SUM(FareAmount) × 100%`. Chỉ tính trên chuyến **thanh toán thẻ tín dụng** có `FareAmount > 0`, vì tiền boa tiền mặt không được ghi nhận. Trong mart: `sum(credit_tip_amount) / sum(credit_fare_amount)`. Trung bình tỷ lệ boa từng chuyến là `sum(sum_trip_tip_rate) / sum(valid_tip_rate_trips)`, cùng tập chuyến.
- Định nghĩa cột mart và DAX tương ứng: xem [olap.md](olap.md) mục công thức và `powerbi/dax/measures.dax`.

---

## 2. Quy tắc Làm sạch Dữ liệu (ETL Data Quality Rules)

Trong quá trình nạp từ `stage.stg_yellow_taxi_trips` sang Fact, các bản ghi vi phạm các điều kiện sau sẽ bị loại bỏ. Từ 18/11/2026 các điều kiện này được tính một lần trong staging thành cờ `is_valid_for_fact`; Fact chỉ lọc `WHERE stg.is_valid_for_fact`. Từ 06/12/2026 (#19) mỗi điều kiện là một Rule `EXCLUDE_FROM_FACT` có cờ riêng, và `is_valid_for_fact = NOT (hợp các cờ đó)`:
1. **Lỗi thời gian di chuyển:** `tpep_dropoff_datetime <= tpep_pickup_datetime` (thời lượng chuyến đi $\le 0$): DQ04, DQ05.
2. **Ngoài phạm vi nghiên cứu:** giờ đón ngoài kỳ phân tích (`dbt/seeds/analysis_period.csv`, #32; hiện trước `2024-01-01` hoặc từ `2026-01-01`): DQ02.
3. **Lỗi tài chính âm:** `fare_amount < 0` hoặc `total_amount < 0` (các giao dịch tranh chấp, hủy cước, hoàn tiền): DQ10.
4. **Thiếu giá trị bắt buộc:** giờ đón, giờ trả, `fare_amount`, `total_amount` hoặc `trip_distance` NULL: DQ15.
5. **Lỗi cự ly âm:** `trip_distance < 0`: DQ16.

Số hành khách NULL, 0 hoặc âm (#27) không làm loại chuyến: Fact ghi `passengercount = 0`, nhóm `NONE`.

---

## 3. Cấu trúc dbt

Cách chạy xem [mục 0](#0-chạy-và-cơ-chế-nạp). Các file liên quan trong `dbt/`:
- **File cấu hình:** `dbt/dbt_project.yml` và `dbt/profiles.yml`.
- **Macro xử lý schema:** `dbt/macros/generate_schema_name.sql` (giữ đúng schema `dds`).
- **Model Fact:** `dbt/models/dds/facts/fact_taxi_trips.sql`.
- **Tests tự động:** `dbt/models/dds/facts/schema.yml` (`not_null`, `relationships`) và `dbt/tests/facts/assert_fact_matches_staging.sql`.

Chạy kiểm thử dbt:
```powershell
.\tasks.ps1 dbt-test fact_taxi_trips
```
*Kết quả 18/11/2026 (24 tháng):* `Done. PASS=18 WARN=0 ERROR=0`

---

## 4. Dùng Fact cho báo cáo

Power BI không đọc Fact trực tiếp. Dashboard đọc 5 OLAP mart tổng hợp từ Fact (xem [olap.md](olap.md)) và các Dimension, xuất ra Parquet bằng `.\tasks.ps1 export-bi` (xem [powerbi.md](powerbi.md)). Các measure phái sinh ở mục 1.5 được viết bằng DAX trong `powerbi/dax/measures.dax`, tính từ tổng của mart.
