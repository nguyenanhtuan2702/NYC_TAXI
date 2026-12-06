## 4. Thiết kế kiến trúc 3 tầng kho dữ liệu

### 4.1. Tổng quan kiến trúc Source > Staging > DDS > Mart > BI

Kho dữ liệu chia thành 3 tầng chính theo đề bài: **Staging**, **DDS** (Data Distribution Service, mô hình Star Schema) và tầng phục vụ phân tích (**OLAP mart** và **Power BI**). Dữ liệu đi một chiều từ nguồn tới báo cáo; tầng sau chỉ đọc tầng trước, không ghi ngược lại.

[Chèn Hình 4.1: Sơ đồ kiến trúc tổng thể]

Luồng dữ liệu:

Nguồn TLC (Parquet, CSV, Shapefile) → Mage nạp vào raw → dbt: stage → dds (Dimension, Fact) → olap (mart) → xuất Parquet → Power BI

| Tầng | Schema trong DuckDB | Nội dung | Công cụ tạo |
|---|---|---|---|
| Source | (file) | 24 file Parquet Yellow Taxi 2024-01 đến 2025-12; Taxi Zone Lookup (CSV); Taxi Zone Boundaries (Shapefile ZIP) | Tải từ trang TLC |
| Staging | raw, control, stage, snapshots | Bản sao nguyên trạng của nguồn, nhật ký nạp, view chuẩn hóa và gắn cờ chất lượng, lịch sử khu vực (SCD2) | Mage (raw, control), dbt (stage, snapshots) |
| DDS | dds | 8 bảng Dimension và bảng FactTaxiTrip (Star Schema) | dbt |
| Mart / OLAP | olap | 5 bảng tổng hợp phục vụ từng nhóm câu hỏi | dbt |
| Chất lượng dữ liệu | dq | Danh mục Rule và thống kê vi phạm theo Rule | dbt |
| Trình bày | (file data/bi/*.parquet) | Dashboard Power BI 7 trang | Python xuất Parquet, Power BI |

Toàn bộ kho nằm trong một file DuckDB (data/warehouse/nyc_taxi.duckdb). Pipeline Mage nyc_taxi_e2e chạy tuần tự 6 bước:

1. Nạp Zone Lookup.
2. Ghi Zone Lookup vào raw.
3. Nạp chuyến đi vào raw.
4. dbt build (staging, Dimension, Fact, mart và toàn bộ test).
5. Kiểm thử QA.
6. Xuất dữ liệu cho Power BI.

Mỗi bước chỉ chạy khi bước trước thành công.

Số liệu kho sau lượt chạy ngày 06/12/2026:

| Bảng | Số dòng |
|---|---:|
| raw.yellow_tripdata | 89.892.322 |
| stage.stg_yellow_taxi_trips | 89.892.322 (giữ đủ dòng, không lọc) |
| dds.facttaxitrip | 85.745.246 (chuyến hợp lệ) |
| Tổng doanh thu trong Fact | 2.475.529.050,41 USD |

### 4.2. Tầng Source: Parquet, CSV, Shapefile

| Nguồn | Định dạng | Phạm vi nhóm dùng | Cách lấy |
|---|---|---|---|
| Yellow Taxi Trip Records | Parquet, mỗi tháng một file | 24 tháng 2024-01 đến 2025-12 | Tải tự động từ trang TLC (d37ci6vzurychx.cloudfront.net/trip-data/) vào data/raw |
| Taxi Zone Lookup | CSV, 265 dòng | Toàn bộ | data/reference/taxi_zone_lookup.csv |
| Taxi Zone Boundaries | Shapefile ZIP | Toàn bộ | data/reference/taxi_zones.zip, chuyển sang TopoJSON và tọa độ tâm khu vực cho bản đồ Power BI |

Kỳ phân tích chỉ khai báo ở một chỗ là file dbt/seeds/analysis_period.csv. Bộ nạp, staging, DimDate, bộ kiểm thử và script tải dữ liệu đều đọc file này. Muốn mở rộng sang 2026 chỉ cần sửa file, không sửa code.

Tên và kiểu cột của file nguồn được ánh xạ sang bảng raw qua file dbt/seeds/raw_trip_column_mapping.csv (20 cột). Nếu TLC đổi tên cột, chỉ cần sửa file này. Trước khi nạp, bộ nạp kiểm tra mapping có khớp bảng raw không.

### 4.3. Tầng Staging: schema raw, control, stage, snapshots

Tầng Staging gồm 4 schema:

| Schema | Bảng / view | Vai trò |
|---|---|---|
| raw | yellow_tripdata, taxi_zone_lookup | Bản sao nguyên trạng của nguồn, chỉ đổi tên cột về snake_case và ép kiểu theo mapping. Thêm 4 cột kiểm toán: source_file_name, source_row_number, batch_id, load_datetime |
| control | etl_control | Nhật ký nạp: mỗi lần nạp một file là một dòng (batch_id, trạng thái SUCCESS/FAILED, số dòng đọc, nạp, từ chối, thời điểm, lỗi) |
| control | source_file_meta | Phiên bản file nguồn đã nạp (ETag, kích thước). Dùng để phát hiện TLC phát hành lại file và nạp lại |
| control | analysis_period, raw_trip_column_mapping | Cấu hình kỳ phân tích và mapping cột |
| stage | stg_yellow_taxi_trips (view) | Chuẩn hóa nhẹ, thêm cột dẫn xuất (tháng nguồn, thời lượng phút, tổng thành phần tiền) và 16 cờ chất lượng is_* ứng với 16 Rule DQ01–DQ16. Không lọc dòng nào. Cột is_valid_for_fact quyết định dòng có vào Fact không |
| stage | stg_taxi_zone_lookup (view) | Chuẩn hóa Zone Lookup |
| snapshots | snap_taxi_zone_lookup | Lịch sử thay đổi khu vực (SCD Type 2), nguồn của DimLocation |

Cách nạp vào raw:

- Nạp theo từng file tháng. Mỗi file là một batch, ghi dữ liệu và nhật ký trong cùng một giao dịch: lỗi giữa chừng thì cả dữ liệu lẫn nhật ký đều không đổi.
- Tháng đã nạp SUCCESS được bỏ qua. File bị TLC phát hành lại (ETag hoặc kích thước khác) thì tự tải và nạp lại.
- File thiếu cột bắt buộc thì lượt nạp FAILED, không nạp cột thiếu thành NULL. Riêng cbd_congestion_fee được phép thiếu ở các file trước 2025-01.

Quy tắc chất lượng không viết cứng trong SQL. Danh mục Rule nằm trong bảng dq.dq_rules (16 Rule, cột rule_type cho biết cách xử lý). Có 3 cách xử lý:

- EXCLUDE_FROM_FACT: loại khỏi Fact.
- EXCLUDE_FROM_AVG: giữ trong Fact nhưng loại khỏi phép tính trung bình.
- FLAG_ONLY: chỉ gắn cờ.

Ngưỡng của Rule (24 giờ, 100 mph, dung sai 0,01 USD) đọc từ bảng này. Thống kê số dòng vi phạm theo Rule và tháng nằm ở dq.dq_rule_violations.

### 4.4. Tầng DDS: schema dds (Dimension và Fact)

Tầng DDS cài đặt Star Schema đã thiết kế ở mục 3.

| Bảng | Số dòng | Khóa thay thế (SK) | Ghi chú |
|---|---:|---|---|
| dimdate | 763 | YYYYMMDD | Từ 01/01/2024 tới hết tháng thứ 2 sau kỳ (31/01/2026), sinh từ cấu hình kỳ phân tích; có 2 vai trò: ngày đón, ngày trả |
| dimtime | 1.441 | giờ × 100 + phút | Mỗi phút trong ngày; khung giờ Morning, Afternoon, Evening, Night; có 2 vai trò |
| dimlocation | 268 | locationid × 100 + versionno | SCD Type 2 (ValidFrom, ValidTo, IsCurrent, VersionNo); cột IsOnMap cho biết khu vực có hình trên bản đồ; có 2 vai trò |
| dimvendor | 7 | vendorid | 1 Creative Mobile Technologies, 2 Curb Mobility, 6 Myle Technologies, 7 Helix (từ điển TLC 2025) |
| dimpaymenttype | 9 | paymenttypeid | Có 0 = Flex Fare |
| dimratecode | 10 | ratecodeid | Có 99 = Unknown |
| dimpassengergroup | 5 | cố định | NONE (0, NULL hoặc âm), 1 khách, 2–4 khách, 5+ khách |
| dimdistancegroup | 4 | cố định | Dưới 2 dặm [0, 2), 2–5 dặm [2, 5], trên 5 dặm (5, ∞) |
| facttaxitrip | 85.745.246 | | Một dòng là một chuyến hợp lệ, 11 khóa ngoại |

Nguyên tắc thiết kế:

- **SK ổn định:** SK được tính từ khóa tự nhiên, không dùng số tự tăng. Build lại Dimension thì SK không đổi, nên Fact không bị lệch khóa.
- **Dòng đặc biệt:** mọi Dimension có dòng −1 Unknown. Dimension có mã nguồn có thể NULL (khu vực, vendor, thanh toán, mã giá) có thêm −2 Missing code (mã NULL) và −3 Unmapped code (mã không có trong từ điển). Fact không có dòng nào mang khóa −1.
- **Fact chỉ nhận chuyến hợp lệ:** chuyến hợp lệ là chuyến không vi phạm Rule loại EXCLUDE_FROM_FACT. Đó là các trường hợp:
  - đón ngoài kỳ phân tích;
  - trả trước đón;
  - thời lượng bằng 0;
  - tiền âm;
  - thiếu giá trị bắt buộc;
  - quãng đường âm.
- **Fact nạp gia tăng (incremental) theo batch:** chỉ nạp file mới hoặc file vừa nạp lại. Khi nạp lại một file, các dòng cũ của file đó bị xóa trước khi nạp, nên không bị trùng. File đã bị xóa khỏi raw cũng được dọn khỏi Fact.
- **Cột kiểm toán:** Fact giữ sourcefilename, sourcerownumber, batchid, loadedat để truy ngược mỗi dòng về dòng gốc trong file nguồn.

### 4.5. Tầng Mart/OLAP và tầng trình bày (Power BI)

Tầng OLAP gồm 5 bảng tổng hợp sẵn từ Fact. Power BI đọc mart, không đọc Fact 85 triệu dòng, nên dashboard phản hồi nhanh.

| Mart | Số dòng | Grain | Phục vụ câu |
|---|---:|---|---|
| mart_trips_daily | 1.411.379 | ngày đón × khu vực đón × hãng × thanh toán × mã giá | A1, A2, A3, A6, A8, B2, B3 |
| mart_hourly_activity | 8.859.984 | vai trò (đón/trả) × ngày × giờ × khu vực × hãng | A2 (mức giờ), A4, B5b |
| mart_routes_monthly | 823.930 | tháng × khu vực đón × khu vực trả | A7, B5a |
| mart_trip_profile | 20.029 | tháng × quận đón × nhóm khách × mã giá × nhóm cự ly × thanh toán | A5, B1, B3 |
| mart_monthly_kpi | 24 | tháng | B2, B3, B4 |

Mọi measure trong mart đều cộng dồn được:

- tổng số chuyến, tổng hành khách, tổng quãng đường, tổng thời lượng, tổng từng khoản tiền;
- số chuyến hợp lệ cho từng loại trung bình.

Các trung bình (doanh thu/chuyến, vận tốc, tỷ lệ tiền boa) được tính lại trong Power BI bằng tổng chia tổng, nên vẫn đúng khi lọc theo bất kỳ chiều nào.

Tầng trình bày:

- **Xuất dữ liệu:** bước cuối của pipeline xuất 5 mart và 7 Dimension ra data/bi/*.parquet, kèm file _manifest.json ghi số dòng và mã băm từng file. Bộ file được xuất theo kiểu "cả bộ hoặc không gì cả": lỗi giữa chừng thì Power BI vẫn giữ bộ cũ.
- **Vì sao không đọc thẳng DuckDB:** Power BI cần thêm driver ODBC, và khi Power BI giữ kết nối thì pipeline không ghi được vào DuckDB.
- **Template:** file powerbi/dashboard/NYC_Taxi_Dashboard.pbit có 7 trang:
  1. Tổng quan;
  2. Doanh thu khu vực và hãng;
  3. Thanh toán;
  4. Thời điểm đón/trả;
  5. Hồ sơ chuyến đi;
  6. Tuyến và bản đồ;
  7. Xu hướng và so sánh kỳ.
- **Bản đồ:** dùng file TopoJSON dựng từ Shapefile.

### 4.6. Môi trường triển khai: Docker, DuckDB, dbt, Mage.ai, Power BI

| Thành phần | Phiên bản | Vai trò |
|---|---|---|
| Docker Desktop | | Chạy một container nyc-mage, gồm Mage, dbt và DuckDB. Repo được mount vào container nên file dữ liệu và kho nằm trên máy host |
| DuckDB | 1.5.6 | Kho dữ liệu dạng file, lưu theo cột, chạy ngay trong tiến trình Mage/dbt, không cần máy chủ database riêng |
| dbt-core + dbt-duckdb | 1.12 | Biến đổi dữ liệu staging → dds → olap bằng SQL; test dữ liệu; snapshot SCD2; seed cấu hình và Rule |
| Mage.ai | 0.9.79 | Điều phối pipeline nyc_taxi_e2e: lịch chạy, thử lại khi lỗi, cảnh báo |
| Python | | Bộ nạp raw, bộ kiểm thử QA, script xuất Parquet cho Power BI |
| Power BI Desktop | | Dashboard |

Lý do chọn DuckDB:

- Dữ liệu gần 90 triệu dòng, chỉ phục vụ phân tích, không có giao dịch đồng thời. DuckDB lưu theo cột, quét và tổng hợp nhanh.
- Kho chỉ là một file, cài đặt đơn giản: thành viên nào cũng dựng lại được bằng Docker.
- Hạn chế: chỉ một tiến trình được ghi tại một thời điểm. Vì vậy pipeline chạy tuần tự, và lịch chạy không cho hai lượt chạy chồng nhau.

Vận hành:

- **Lịch chạy:** trigger monthly_e2e chạy lúc 03:00 sáng ngày 2 hằng tháng (giờ Việt Nam), vì TLC phát hành dữ liệu theo tháng. Giới hạn 2 giờ một lượt.
- **Thử lại khi lỗi:** các bước nạp, dbt và xuất dữ liệu thử lại tối đa 2 lần, thời gian chờ tăng dần.
- **Cảnh báo lỗi:** bước nào lỗi (sau khi hết lượt thử lại) thì ghi vào data/warehouse/alerts/pipeline_alerts.jsonl, và gửi webhook nếu có cấu hình.
- **Thời gian chạy:** một lượt thường (không có tháng mới) khoảng 2–3 phút. Dựng lại toàn bộ kho (dbt build --full-refresh) khoảng 18 phút.
- **Lệnh vận hành:** gom trong tasks.ps1 (up, e2e, status, qa, export-bi). Hướng dẫn chi tiết ở Phụ lục B.

## 9. Kiểm thử

### 9.1. Thiết kế bộ kiểm thử

**Mục tiêu:** chứng minh dữ liệu trên dashboard đúng với nguồn. Cụ thể:

- không mất dòng, không nhân dòng giữa các tầng;
- khóa và quan hệ đúng;
- quy tắc làm sạch được áp dụng đúng;
- pipeline xử lý đúng các tình huống lỗi.

**Bốn lớp kiểm thử:**

| Lớp | Công cụ | Chạy khi nào | Phạm vi |
|---|---|---|---|
| 1. dbt test | schema test, singular test, unit test của dbt | Mỗi lần dbt build, ngay sau model được test | Từng model: khóa, NOT NULL, quan hệ, quy tắc nghiệp vụ |
| 2. QA runner | tests/run_quality_tests.py, mở DuckDB chỉ đọc | Sau dbt build, trước khi xuất Power BI (bước 5 của pipeline) | Xuyên tầng: đối chiếu số dòng raw → stage → dds → olap, nhật ký nạp, hợp đồng schema |
| 3. Kịch bản lỗi | 4 script Python, chạy trên kho tạm | Khi sửa code | Giả lập tình huống lỗi, kiểm tra hệ thống phản ứng đúng |
| 4. Kiểm thử âm tính | Cố ý tạo dữ liệu lỗi | Khi thêm kiểm tra mới | Chứng minh bộ test bắt được lỗi thật |

Lớp 2 kiểm tra những điều dbt không thấy:

- nhật ký nạp khớp số dòng thật;
- schema tầng raw (do Mage tạo, không do dbt);
- kết nối thật sự chỉ đọc.

**Phạm vi theo 6 tầng:**

| Tầng | Kiểm tra gì |
|---|---|
| Staging (raw, stage) | Schema raw khớp thiết kế; nhật ký nạp khớp số dòng; không trùng, không mất dòng; staging giữ đủ dòng của raw; cờ chất lượng không NULL |
| Dimension | SK không NULL, không trùng; đúng dòng Unknown; SCD2 của DimLocation hợp lệ; mọi mã của staging có trong Dimension |
| Fact | Số dòng theo từng file khớp staging; không trùng; 11 khóa ngoại đều có trong Dimension; measure tuân thủ quy tắc làm sạch |
| Mart | Tổng chuyến, hành khách, doanh thu của mọi mart khớp Fact; tháng KPI liên tục |
| Pipeline | Môi trường và cấu hình hợp lệ; nạp an toàn khi lỗi; dừng pipeline khi QA lỗi |
| Dashboard | Mart đủ cột Power BI cần; bộ file xuất cho Power BI an toàn khi lỗi; số liệu visual khớp truy vấn SQL |

**Tiêu chí đạt:**

- Mọi dbt test PASS. Test lỗi thì model phía sau không build, pipeline dừng.
- QA runner không có kiểm tra nào FAIL, và không có kiểm tra **bắt buộc** nào bị BLOCKED (không chạy được). Mọi kiểm tra đều bắt buộc, trừ PF-COMPOSE-01 (chỉ kiểm tra cú pháp file docker-compose trên máy host).
- Mã thoát của QA runner:

| Mã | Kết quả | Pipeline |
|---:|---|---|
| 0 | PASS | Xuất dữ liệu cho Power BI |
| 1 | FAIL | Dừng, Power BI giữ dữ liệu cũ |
| 2 | WARN (chỉ kiểm tra không bắt buộc bị BLOCKED) | Cảnh báo, vẫn xuất dữ liệu |
| 3 | BLOCKED (kiểm tra bắt buộc không chạy được) | Dừng |

**Nguyên tắc an toàn:** QA runner mở DuckDB ở chế độ chỉ đọc, và tự chứng minh bằng cách thử một lệnh CREATE TABLE, yêu cầu lệnh đó bị từ chối. Mỗi lượt QA ghi log JSON và Markdown vào docs/test_plans_and_logs/runs/, gồm kỳ vọng, giá trị thực tế và thời gian của từng kiểm tra.

### 9.2. Test case và kết quả theo từng tầng

Kết quả lượt chạy ngày 06/12/2026, toàn bộ 24 tháng:

- dbt build --full-refresh: 151 nút;
- QA full: log run_20261206T144013Z.

**Tầng Staging**

| Mã | Kiểm tra | Kỳ vọng | Kết quả |
|---|---|---|---|
| RAW-SCH-01, RAW-SCH-02 | Schema raw khớp DDL | Đủ cột, đúng kiểu | PASS |
| RAW-REC-01..03 | Nhật ký nạp | Lượt SUCCESS tự khớp; lượt cuối mỗi file SUCCESS; số dòng raw = số dòng đã nạp | PASS |
| RAW-DUP-01, RAW-DUP-02 | Không trùng, không mất dòng trong mỗi file | source_row_number liên tục 1..N, không trùng | PASS |
| STG-REC-01 | Staging giữ đủ dòng raw | 89.892.322 = 89.892.322 | PASS |
| STG-VAL-01 | Cờ chất lượng không NULL | Mọi cờ is_* là true/false | PASS |
| assert_stg_trips_match_raw (dbt) | Số dòng theo file staging = raw | 0 dòng lệch | PASS |
| assert_zone_lookup_valid (dbt) | Zone Lookup dùng được | Mã không NULL, không trùng, tên không rỗng | PASS |
| assert_dq_rules_match_flags (dbt) | Mỗi cờ có đúng một Rule và ngược lại | 16 cờ = 16 Rule | PASS |
| assert_fact_exclusion_matches_rules (dbt) | Điều kiện loại khỏi Fact khớp bảng Rule | 6 Rule EXCLUDE_FROM_FACT = 6 cờ dùng để loại | PASS |
| Unit test ngưỡng (dbt) | Đổi ngưỡng trong bảng Rule thì cờ đổi theo, không sửa SQL | 5 chuyến giả lập, 2 bộ ngưỡng | PASS |
| Unit test NULL và giá trị âm (dbt) | NULL → DQ15, quãng đường âm → DQ16, số khách âm → DQ07 | 10 chuyến giả lập | PASS |

**Tầng Dimension**

| Mã | Kiểm tra | Kỳ vọng | Kết quả |
|---|---|---|---|
| SM-Dim* (8 kiểm tra) | 8 Dimension đủ cột, có đúng một dòng Unknown | SK = −1 xuất hiện 1 lần | PASS |
| DIM-SCH-* (8 kiểm tra) | SK và khóa tự nhiên không NULL, không trùng | DimDate 763 dòng, DimTime 1.441 dòng | PASS |
| DIM-SCD-01, DIM-SCD-02 | SCD2 DimLocation | Mỗi mã đúng 1 bản hiện hành, các bản nối liền; đủ mọi phiên bản của snapshot | PASS |
| DIM-MAP-01, DIM-MAP-02 | Mọi mã trong staging có trong Dimension; nhãn đúng từ điển TLC 2025 | 0 mã thiếu | PASS |
| assert_analysis_period_valid (dbt) | DimDate phủ đúng kỳ phân tích | Không thiếu, không thừa ngày | PASS |

**Tầng Fact**

| Mã | Kiểm tra | Kỳ vọng | Kết quả |
|---|---|---|---|
| FACT-REC-01, assert_fact_matches_staging | Số dòng Fact theo từng file = số dòng hợp lệ của staging | Khớp cả số dòng, tổng và tổng bình phương số thứ tự dòng | PASS (85.745.246 dòng) |
| FACT-DUP-01 | Không trùng (file, số thứ tự dòng) | 0 trùng | PASS |
| FACT-KEY-01 | Không có khóa Unknown (−1) | 0 dòng ở cả 11 khóa | PASS |
| FACT-REF-01, 11 test relationships (dbt) | Mọi khóa ngoại có trong Dimension | 0 khóa mồ côi | PASS |
| FACT-VAL-01 | Measure tuân thủ quy tắc làm sạch | TotalTrips = 1; trả sau đón; đón trong kỳ; tiền, quãng đường không âm | PASS |
| Unit test Fact (3 test) | Tách −1/−2/−3; biên nhóm cự ly đúng mốc 2 và 5 dặm; số khách âm thành 0, nhóm NONE | Đúng từng chuyến giả lập | PASS |

**Tầng Mart**

| Mã | Kiểm tra | Kỳ vọng | Kết quả |
|---|---|---|---|
| SM-olap.* (5 kiểm tra) | 5 mart tồn tại, có dữ liệu | Số dòng > 0 | PASS |
| OLAP-REC-01, assert_olap_marts_reconcile_fact | Tổng của mọi mart khớp Fact | Chuyến, hành khách bằng nhau; doanh thu lệch < 1 USD | PASS (doanh thu 2.475.529.050,41 USD khớp ở cả 5 mart) |
| OLAP-KPI-01 | mart_monthly_kpi đủ 24 tháng liên tục | Không trùng, không thiếu tháng | PASS |
| assert_trip_profile_speed_valid | Vận tốc tổng thể (câu B1) lấy đúng tập chuyến hợp lệ | Vận tốc trong (0, 100 mph] | PASS |
| assert_speed_rule_consistent_across_layers | Ngưỡng 100 mph khớp giữa staging và mart | Số chuyến có vận tốc hợp lệ bằng nhau ở hai tầng | PASS |

**Tầng Pipeline**

| Mã / script | Kiểm tra | Kết quả |
|---|---|---|
| PF-REPO-01, PF-CFG-01, PF-ENGINE-01, PF-DB-DRIVER, PF-DB-CONNECT, PF-DB-READONLY | Đủ file; cấu hình kỳ và mapping hợp lệ; engine DuckDB 1.5.x; mở được file ở chế độ chỉ đọc; lệnh ghi bị từ chối | PASS |
| PF-COMPOSE-01 | Cú pháp docker-compose.yml (chỉ chạy trên máy host) | NOT APPLICABLE (lượt này chạy trong container) |
| tests/test_ingest_edge_cases.py | Tên file, tháng sai; lỗi giữa chừng khi nạp (raw, nhật ký, metadata cùng không đổi); nạp lại sau lỗi; nguồn TLC đổi phiên bản; CSV khu vực rỗng, sai header, trùng mã | 49/49 PASS |
| tests/test_dbt_scenarios.py | Nạp lại file có 0 dòng hợp lệ; xóa file khỏi raw; đổi tên khu vực → SCD2 đóng/mở phiên bản đúng | 19/19 PASS |
| tests/test_project_config.py | Đổi kỳ phân tích thì bộ nạp đổi theo; cấu hình sai bị báo lỗi; nguồn đổi tên cột chỉ cần sửa file mapping | 20/20 PASS |
| Lượt e2e | 6/6 bước completed, QA trong pipeline 51 PASS, 0 FAIL | PASS |

**Tầng Dashboard**

| Mã / script | Kiểm tra | Kết quả |
|---|---|---|
| OLAP-SCH-01 | Mỗi mart có đủ cột Power BI cần, không có kiểu HUGEINT (Power BI không đọc được) | PASS |
| tests/test_export_bi.py | Lỗi khi xuất hoặc tiến trình bị dừng giữa chừng → data/bi giữ nguyên bộ cũ; gói zip đúng bộ vừa xuất | 20/20 PASS |
| Đối chiếu visual với SQL | Số liệu từng visual A1–A8, B1–B5 khớp truy vấn SQL trên mart | [Khoa bổ sung kết quả] |

**Kiểm thử âm tính:** cố ý tạo lỗi để chứng minh bộ test bắt được.

| Tình huống cố ý tạo | Kỳ vọng | Kết quả |
|---|---|---|
| Nạp trùng 10 dòng file 2024-01, xóa 1 dòng file 2024-02 | RAW-DUP-01, RAW-REC-03 FAIL, mã thoát 1 | Đúng |
| Nạp trùng dòng 12 và 18, mất dòng 10 và 20 (số dòng, min, max, tổng không đổi) | Kiểm tra cũ bỏ sót; RAW-DUP-01 (thêm tổng bình phương) và RAW-DUP-02 phát hiện | Đúng, báo đúng file lỗi |
| Đường dẫn DuckDB trỏ tới file không tồn tại | Kiểm tra bắt buộc BLOCKED, mã thoát 3 | Đúng |
| Một tiến trình khác giữ khóa ghi file DuckDB | Mã thoát 3 | Đúng |
| Mart thử thiếu cột zone; cột total_trips kiểu HUGEINT | OLAP-SCH-01 FAIL đúng cột | Đúng |
| Bước QA trong pipeline nhận mã 0, 1, 2, 3, 5 | Dừng ở 1, 3, 5; chạy tiếp ở 0, 2 | Đúng |

### 9.3. Danh sách lỗi phát hiện và cách khắc phục

Nhóm rà soát code và chạy kiểm thử, phát hiện 39 vấn đề (đánh số #1–#39). Các lỗi về dữ liệu và pipeline:

| # | Lỗi phát hiện | Ảnh hưởng | Cách khắc phục | Kiểm chứng |
|---|---|---|---|---|
| #1, #2, #3, #9 | Quy tắc làm sạch viết cứng trong SQL; không có danh mục Rule, không đếm được số dòng vi phạm | Không truy vết được vì sao dòng bị loại; đổi ngưỡng phải sửa code | Bảng Rule dq.dq_rules (seed dbt), ngưỡng đọc từ bảng; bảng thống kê dq.dq_rule_violations | Unit test đổi ngưỡng; assert_dq_rules_match_flags |
| #4 | Fact chỉ nạp batch mới hơn batch lớn nhất; nạp lại file có 0 dòng hợp lệ thì Fact giữ dòng cũ | Fact lệch staging | Fact xóa rồi nạp lại theo file; dọn file đã bị xóa khỏi raw | test_dbt_scenarios.py |
| #5 | QA bị BLOCKED vẫn xuất dữ liệu cho Power BI | Dashboard có thể hiện dữ liệu chưa được kiểm | Quy định kiểm tra bắt buộc; BLOCKED ở kiểm tra bắt buộc thì dừng pipeline (mã thoát 3) | Kiểm thử âm tính mã thoát 0–5 |
| #17, #21 | Xuất Parquet thay từng file; lỗi giữa chừng để lại bộ file lẫn cũ và mới | Power BI đọc dữ liệu không nhất quán | Xuất cả bộ vào thư mục tạm, kiểm đủ rồi mới thay; đóng gói zip kèm manifest | test_export_bi.py |
| #18 | Ghi dữ liệu raw xong mới ghi nhật ký SUCCESS, ở hai giao dịch khác nhau | Lỗi giữa hai bước thì dữ liệu và nhật ký lệch nhau | Ghi dữ liệu, nhật ký và metadata trong cùng một giao dịch | test_ingest_edge_cases.py |
| #19 | So sánh với NULL cho kết quả NULL nên cờ = false; dòng thiếu giá trị bị loại khỏi Fact mà không cờ nào bật | Không biết vì sao dòng mất | Thêm Rule DQ15 (thiếu giá trị bắt buộc), DQ16 (quãng đường âm); cờ luôn true/false | Unit test; assert_fact_exclusion_matches_rules |
| #24 | File từng SUCCESS rồi FAILED khi nạp lại vẫn bị coi là đã xong; không phát hiện TLC phát hành lại file | Raw thiếu hoặc giữ dữ liệu cũ | Tính trạng thái theo lượt nạp gần nhất; so ETag, kích thước với control.source_file_meta, khác thì tải và nạp lại; mất mạng thì ghi UNVERIFIED | test_ingest_edge_cases.py |
| #25 | Tên file, tháng sai (tháng 13, ngoài kỳ) không bị chặn; script tải dữ liệu lỗi vẫn thoát mã 0 | Nạp sai tháng; lỗi tải không ai biết | Kiểm tên file và tháng trước khi nạp; script tải thoát mã 1 khi còn file lỗi | test_ingest_edge_cases.py |
| #26 | CSV khu vực rỗng, sai header hoặc trùng mã vẫn được nạp | Xóa mất danh mục khu vực | Kiểm CSV trước; lỗi thì giữ danh mục cũ | test_ingest_edge_cases.py, assert_zone_lookup_valid |
| #27 | Số khách âm được xếp nhóm Unknown | Sai thống kê theo nhóm khách | Số khách âm xử lý như thiếu: Fact ghi 0, nhóm NONE | Unit test ut_fact_passenger_negative |
| #28, #29 | Staging tính vận tốc từ thời lượng chưa làm tròn, mart tính từ thời lượng đã làm tròn | 48 chuyến quanh mốc 100 mph bị xếp khác nhau ở hai tầng | Hai tầng dùng cùng độ chính xác; ngưỡng đọc từ bảng Rule | assert_speed_rule_consistent_across_layers |
| #30 | Mọi trường hợp lạ dồn chung nhãn Unknown; vendor 6, 7 chưa có trong từ điển | 13.525.377 chuyến Flex Fare bị gắn mã giá Unknown; 562.182 chuyến vendor 6, 7 bị gắn cờ mã lạ | Tách −1 Unknown, −2 Missing code, −3 Unmapped code; cập nhật từ điển TLC 2025 | DIM-MAP-02, unit test ut_fact_unknown_split |
| #32 | Kỳ 2024–2025 viết cứng ở nhiều file | Đổi kỳ dễ sót chỗ | Gom về một file cấu hình analysis_period.csv | test_project_config.py, assert_analysis_period_valid |
| #33 | Kiểm tra số dòng, min, max, tổng không phát hiện được dòng trùng bù đúng dòng mất | Bỏ sót lỗi nạp | Thêm tổng bình phương và kiểm tra đếm distinct | Kiểm thử âm tính |
| #34 | YAML của Fact chỉ kiểm 7/11 khóa ngoại; chưa thử luồng đổi khu vực | Khóa mồ côi không bị phát hiện | Đủ 11 test relationships; kịch bản đổi tên khu vực (SCD2) | test_dbt_scenarios.py |
| #35 | Mapping cột nguồn viết trong code Python | TLC đổi tên cột thì phải sửa code | Đưa ra file raw_trip_column_mapping.csv; bộ nạp kiểm mapping trước khi nạp | test_project_config.py, PF-CFG-01 |
| #37 | Khe hở biên nhóm cự ly (5,0000 → 5,0001) | Chuyến đúng mốc rơi vào Unknown | Biên nửa mở theo đúng nhãn | Unit test ut_fact_distance_group_bounds |
| #38 | Truy vấn khảo sát dòng trùng cố định một tháng | Không khảo sát được tháng khác | Tham số hóa tháng trong lệnh profile | Chạy với 2024-03, tháng sai bị từ chối |

Các vấn đề còn lại thuộc dashboard (#6–#16, #20, #22, #23, #36) và tài liệu (#31, #39) được xử lý ở mục 7, 8 và trong repo.

[Khoa, Vân bổ sung kết quả xử lý từng mục dashboard nếu cần]

### 9.4. Tổng kết kiểm thử

| Lớp | Số case | Đạt | Tỷ lệ đạt |
|---|---:|---:|---:|
| dbt: schema test | 109 | 109 | 100% |
| dbt: singular test | 14 | 14 | 100% |
| dbt: unit test | 7 | 7 | 100% |
| QA runner (qa full) | 58 | 57 (1 NOT APPLICABLE, không bắt buộc) | 100% số kiểm tra áp dụng |
| Kịch bản lỗi (4 script) | 108 | 108 | 100% |
| Kiểm thử âm tính | 6 tình huống | 6 | 100% |

- Lượt dbt build --full-refresh ngày 06/12/2026: 151/151 nút PASS, gồm 17 model, 3 seed, 1 snapshot và 130 test (109 schema + 14 singular + 7 unit), 1.106 giây.
- QA full: 57 PASS, 0 FAIL, 0 BLOCKED, mã thoát 0, 305 giây. Lâu nhất là các kiểm tra quét toàn bảng: FACT-DUP-01 102 giây, RAW-DUP-02 88 giây, STG-VAL-01 54 giây.
- Số liệu sau mọi lần sửa đều khớp giữa các tầng: raw 89.892.322 dòng = staging; Fact 85.745.246 dòng; doanh thu 2.475.529.050,41 USD khớp ở cả 5 mart.
- Bộ kiểm thử phát triển cùng dự án: từ 98 nút dbt và 53 kiểm tra QA (18/11/2026) lên 151 nút dbt và 58 kiểm tra QA (06/12/2026). Mỗi lỗi ở mục 9.3 đều có test tương ứng để không tái phát.
- **Hạn chế:**
  - Fact nạp gia tăng nên sau khi đổi Dimension, bảng Rule hoặc kỳ phân tích phải dựng lại Fact (dbt build --full-refresh), nếu không Fact giữ khóa cũ mà không test nào báo lỗi.
  - Phần đối chiếu visual Power BI với SQL làm thủ công.

## Phụ lục

### Phụ lục A. Mã nguồn

- Repo GitHub: https://github.com/nguyenanhtuan2702/NYC_TAXI
- Nhánh main: bản nộp. Nhánh Deve: bản phát triển mới nhất.

Cấu trúc thư mục:

| Thư mục / file | Nội dung |
|---|---|
| mage/ | Pipeline Mage nyc_taxi_e2e: nạp dữ liệu, gọi dbt, QA, xuất Power BI, cảnh báo |
| dbt/ | Model staging, Dimension, Fact, mart, Rule; seed cấu hình; test dbt |
| sql/ddl/ | Tạo schema và bảng raw, control |
| sql/profiling/ | Truy vấn khảo sát dữ liệu |
| tests/ | QA runner và 4 script kịch bản kiểm thử |
| powerbi/ | Template dashboard (.pbit), truy vấn Power Query, measure DAX, file bản đồ |
| docs/ | Tài liệu kỹ thuật, báo cáo thành phần, log kiểm thử |
| data/reference/ | Zone Lookup CSV, Shapefile |
| HUONG_DAN_CHAY.md | Hướng dẫn cài đặt và chạy |
| tasks.ps1 | Các lệnh vận hành |

### Phụ lục B. Hướng dẫn chạy

**Cần cài:** Git, Docker Desktop, Power BI Desktop (chỉ khi xem dashboard). Mọi lệnh chạy trong PowerShell tại thư mục gốc repo.

| Bước | Lệnh |
|---|---|
| 1. Lấy code | git clone https://github.com/nguyenanhtuan2702/NYC_TAXI.git, rồi Set-Location NYC_TAXI |
| 2. Tạo file môi trường | Copy-Item .env.example .env |
| 3. Mở Docker Desktop | Đợi trạng thái Engine running |
| 4. Khởi động container | .\tasks.ps1 up (giao diện Mage: http://localhost:6789) |
| 5. Chạy toàn bộ pipeline | .\tasks.ps1 e2e (lần đầu tải 24 file và dựng kho, mất khá lâu) |
| 6. Xem trạng thái | .\tasks.ps1 status |
| 7. Kiểm thử đầy đủ | .\tasks.ps1 qa full (khoảng 5 phút; log ở docs\test_plans_and_logs\runs) |
| 8. Mở dashboard | Mở powerbi\dashboard\NYC_Taxi_Dashboard.pbit, nhập RepoFolder là đường dẫn thư mục repo (vd D:\NYC_TAXI), bấm Load |
| 9. Tắt container | .\tasks.ps1 down |

Hướng dẫn đầy đủ và cách xử lý lỗi thường gặp: file HUONG_DAN_CHAY.md trong repo.

### Phụ lục C. Log kiểm thử

| File | Nội dung |
|---|---|
| docs/test_plans_and_logs/runs/run_20261206T144013Z.md | QA full ngày 06/12/2026: 57 PASS, 0 FAIL |
| docs/test_plans_and_logs/runs/run_20261118T115030Z.md | QA full ngày 18/11/2026 (bản đầu tiên) |
| docs/bao_cao/thiet_ke_kiem_thu.md | Danh sách đầy đủ test case |
| docs/bao_cao/metadata.md | Từ điển dữ liệu đầy đủ |

## Tài liệu tham khảo

1. NYC Taxi & Limousine Commission. TLC Trip Record Data. https://www.nyc.gov/site/tlc/about/tlc-trip-record-data.page
2. NYC Taxi & Limousine Commission. Data Dictionary – Yellow Taxi Trip Records (bản 2025). https://www.nyc.gov/assets/tlc/downloads/pdf/data_dictionary_trip_records_yellow.pdf
3. Kimball, R., & Ross, M. (2013). The Data Warehouse Toolkit: The Definitive Guide to Dimensional Modeling (3rd ed.). Wiley.
4. DuckDB Documentation. https://duckdb.org/docs/
5. dbt Documentation (dbt-core, snapshots, unit tests). https://docs.getdbt.com/
6. Mage.ai Documentation. https://docs.mage.ai/
7. Microsoft. Power BI Documentation. https://learn.microsoft.com/power-bi/

## Danh mục hình

[Đánh số lại khi ghép báo cáo. Các mục đánh dấu * là hình người khác phụ trách, ghi theo khung mục lục]

| Hình | Tên | Mục |
|---|---|---|
| Hình 3.1* | Sơ đồ Star Schema | 3.5 |
| Hình 4.1 | Sơ đồ kiến trúc tổng thể Source > Staging > DDS > Mart > BI | 4.1 |
| Hình 5.1* | Luồng pipeline nyc_taxi_e2e trên Mage | 5.4 |
| Hình 7.1–7.8* | Ảnh dashboard cho yêu cầu 1–8 | 7.3–7.10 |
| Hình 8.1–8.6* | Ảnh dashboard cho yêu cầu mở rộng | 8.1–8.6 |

## Danh mục bảng

| Bảng | Tên | Mục |
|---|---|---|
| Bảng 4.1 | Các tầng của kho dữ liệu | 4.1 |
| Bảng 4.2 | Số dòng các bảng chính | 4.1 |
| Bảng 4.3 | Nguồn dữ liệu | 4.2 |
| Bảng 4.4 | Các schema của tầng Staging | 4.3 |
| Bảng 4.5 | Các bảng tầng DDS | 4.4 |
| Bảng 4.6 | Các bảng mart OLAP | 4.5 |
| Bảng 4.7 | Thành phần môi trường triển khai | 4.6 |
| Bảng 9.1 | Bốn lớp kiểm thử | 9.1 |
| Bảng 9.2 | Phạm vi kiểm thử theo 6 tầng | 9.1 |
| Bảng 9.3 | Mã thoát của QA runner | 9.1 |
| Bảng 9.4–9.9 | Test case và kết quả các tầng Staging, Dimension, Fact, Mart, Pipeline, Dashboard | 9.2 |
| Bảng 9.10 | Kiểm thử âm tính | 9.2 |
| Bảng 9.11 | Lỗi phát hiện và cách khắc phục | 9.3 |
| Bảng 9.12 | Tổng kết kiểm thử | 9.4 |
