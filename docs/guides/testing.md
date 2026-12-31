# Kiểm thử: dbt test, runner QA và script kịch bản lỗi

Dự án có ba lớp kiểm thử tự động bổ sung cho nhau (thêm kiểm thử âm tính làm tay, ghi trong `docs/bao_cao/thiet_ke_kiem_thu.md`):

| Lớp | Chạy bằng | Khi nào | Đặc điểm |
|---|---|---|---|
| **dbt test** | `.\tasks.ps1 dbt-build` / `dbt-test` | Mỗi lần build model | Gắn với từng model (schema test + singular test trong `dbt/tests/`); build lỗi thì dừng |
| **Runner QA** | `.\tasks.ps1 qa [suite]` | Sau khi pipeline chạy xong, trước khi dùng dữ liệu (Power BI) | Độc lập với dbt, chỉ đọc, kiểm tra xuyên tầng `raw → stage → dds → olap`, xuất báo cáo JSON + Markdown |
| **Script kịch bản lỗi** | `docker compose exec -T mage python /home/src/tests/test_<tên>.py` | Khi sửa code nạp, dbt hoặc xuất Power BI | 4 script, 108 ca, chạy trên DuckDB tạm; xem mục "Script kịch bản lỗi" bên dưới |

## Runner QA (`tests/run_quality_tests.py`)

Chạy trong container Mage (có sẵn thư viện `duckdb` 1.5.x, cùng phiên bản với file dữ liệu):

```powershell
.\tasks.ps1 qa                # smoke (mặc định)
.\tasks.ps1 qa deep           # smoke + deep, bỏ qua các kiểm tra quét lớn (NOT RUN)
.\tasks.ps1 qa full           # all + --include-large-scans: đầy đủ, ~5-7 phút trên 24 tháng

# Lệnh gốc, có thêm lựa chọn phạm vi (raw | stage | dimension | fact | olap)
docker compose exec -T mage python /home/src/tests/run_quality_tests.py --suite deep --scope fact
```

Mỗi lượt chạy ghi `docs/test_plans_and_logs/runs/run_<thời điểm UTC>.json` và `.md` (không commit, trừ bản mẫu). Trạng thái: `PASS`, `FAIL`, `BLOCKED` (không chạy được do điều kiện trước chưa đạt), `NOT RUN` (cần `--include-large-scans`), `NOT APPLICABLE`.

### Kiểm tra bắt buộc và mã thoát

**Mọi kiểm tra đều bắt buộc**, trừ các mã khai báo trong `OPTIONAL_TESTS` (đầu file `tests/run_quality_tests.py`, mỗi mã kèm lý do). Kiểm tra mới thêm sau này mặc định là bắt buộc. Hiện chỉ có một kiểm tra không bắt buộc:

| Mã | Lý do không bắt buộc |
|---|---|
| `PF-COMPOSE-01` | Chỉ kiểm tra cú pháp `docker-compose.yml` trên máy host, không liên quan đến dữ liệu |

Kiểm tra bắt buộc bị `BLOCKED` (ví dụ không mở được DuckDB vì tiến trình khác đang ghi, hoặc smoke của một tầng chưa đạt nên deep không chạy được) nghĩa là **chưa chứng minh được dữ liệu đúng**, nên bị xử lý như lỗi: pipeline dừng, không xuất Parquet cho Power BI. Trước đây mọi `BLOCKED` chỉ là cảnh báo, nên lượt chạy có thể xuất dữ liệu khi QA chưa kiểm tra gì.

| Mã thoát | Kết quả chung | Ý nghĩa | Pipeline `nyc_taxi_e2e` |
|---:|---|---|---|
| `0` | `PASS` / `PARTIAL` | Không có FAIL, không có BLOCKED (`PARTIAL`: có kiểm tra `NOT RUN` vì không bật quét lớn) | Chạy tiếp |
| `1` | `FAIL` | Có kiểm tra FAIL | **Dừng** |
| `2` | `WARN` | Chỉ có BLOCKED ở kiểm tra không bắt buộc | Cảnh báo `[QA WARN]`, chạy tiếp |
| `3` | `BLOCKED` | Có kiểm tra bắt buộc bị BLOCKED (không có FAIL) | **Dừng** |

Báo cáo Markdown có cột **Bắt buộc**; JSON có trường `mandatory` cho từng kiểm tra, `blocked_mandatory`, `optional_tests` và `exit_code`.

**An toàn:** database mở bằng `duckdb.connect(read_only=True)`; preflight chứng minh bằng cách thử một lệnh `CREATE TABLE` và yêu cầu nó bị từ chối. Runner không gọi Mage, dbt, DDL hay DML. DuckDB chỉ cho một tiến trình ghi: nếu pipeline Mage hoặc dbt đang chạy, preflight báo `BLOCKED`.

Đổi file database cần kiểm tra bằng biến môi trường `DUCKDB_PATH` (ví dụ một bản sao thử nghiệm).

### Các kiểm tra

| Mã | Tầng | Kiểm tra | Quét lớn |
|---|---|---|:---:|
| `PF-REPO-01` | Preflight | Đủ file DDL, pipeline Mage, project dbt, Zone CSV, 2 file cấu hình `analysis_period.csv`, `raw_trip_column_mapping.csv` | |
| `PF-CFG-01` | Preflight | Kỳ phân tích đúng 1 dòng, ngày đầu tháng, đầu ≤ cuối; mapping cột khớp hợp đồng schema raw (#32, #35) | |
| `PF-ENGINE-01` | Preflight | `docker-compose.yml` cấu hình `DUCKDB_PATH`, không có service database riêng | |
| `PF-COMPOSE-01` | Preflight | `docker compose config` hợp lệ (chỉ khi chạy trên host) | |
| `PF-DB-DRIVER/CONNECT/READONLY` | Preflight | duckdb 1.5.x; mở được file; lệnh ghi bị từ chối | |
| `SM-<bảng>` | Smoke | 12 bảng/view (`raw`, `control`, `stage`, `snapshots`, `dds.facttaxitrip`, 5 mart) tồn tại, có dữ liệu | |
| `SM-Dim*` | Smoke | 8 Dimension đủ cột, đúng một dòng Unknown (-1) | |
| `RAW-SCH-01/02` | Deep raw | Hợp đồng schema `raw.*` khớp `sql/ddl/02_create_raw.sql` | |
| `RAW-CMP-01` | Deep raw | Cột kiểm toán `source_file_name`, `load_datetime` NOT NULL | |
| `RAW-REC-01/02` | Deep raw | Lượt nạp SUCCESS tự khớp; lượt nạp cuối của mỗi file không FAILED | |
| `RAW-REC-03` | Deep raw | Số dòng raw theo file = `rows_loaded` của lượt nạp cuối | |
| `RAW-DUP-01` | Deep raw | `source_row_number` liên tục 1..N trong mỗi file: min = 1, max = N, tổng và **tổng bình phương** đúng công thức | |
| `RAW-DUP-02` | Deep raw | `count(distinct source_row_number) = count(*)` trong mỗi file: chặn tuyệt đối dòng trùng bù dòng mất (~25-40 s) | ✔ |
| `STG-REC-01` | Deep stage | Staging giữ đủ dòng của raw | |
| `STG-KEY-01` | Deep stage | `location_id` của Zone Lookup duy nhất, không NULL | |
| `STG-VAL-01` | Deep stage | Mọi cờ `is_*` không NULL; ghi nhận số dòng từng cờ | ✔ |
| `DIM-SCH-*` | Deep dimension | SK, khóa tự nhiên không NULL/không trùng; số dòng Dimension tĩnh | |
| `DIM-SCD-01/02` | Deep dimension | DimLocation SCD2: một bản hiện hành, các bản nối liền, đủ phiên bản của snapshot | |
| `DIM-MAP-02` | Deep dimension | Nhãn tách Unknown (#30): vendor theo từ điển TLC 2025, payment 0 = Flex Fare, −2 Missing code, mã lạ Unmapped code | |
| `DIM-MAP-01` | Deep dimension | Mọi mã trong staging có trong Dimension | ✔ |
| `FACT-KEY-01` | Deep fact | Không có khóa -1 ở cả 11 khóa | |
| `FACT-VAL-01` | Deep fact | Measure tuân thủ quy tắc `is_valid_for_fact` | |
| `FACT-REC-01` | Deep fact | Mỗi file: số dòng, tổng và tổng bình phương `sourcerownumber` bằng staging hợp lệ | ✔ |
| `FACT-DUP-01` | Deep fact | Không trùng cặp (`sourcefilename`, `sourcerownumber`) trong Fact (~20-80 s) | ✔ |
| `FACT-REF-01` | Deep fact | Không khóa mồ côi (anti join 11 Dimension) | ✔ |
| `OLAP-REC-01` | Deep olap | Tổng chuyến, hành khách, doanh thu của 5 mart (mart giờ: từng vai trò) khớp Fact | |
| `OLAP-KPI-01` | Deep olap | `mart_monthly_kpi` không trùng tháng, liên tục | |
| `OLAP-SCH-01` | Deep olap | Mỗi mart có đủ cột Power BI cần (`MART_CONTRACT`, gồm cột mới #6, #7, #12), không cột nào kiểu HUGEINT | |

Một tầng chỉ chạy deep khi các bảng của nó (và tầng phụ thuộc) đã qua smoke; nếu không, ghi `BLOCKED` (bắt buộc, nên pipeline dừng).

**Vì sao thêm tổng bình phương (#33).** Chỉ so số dòng, min, max và tổng thì một dòng trùng có thể bù đúng một dòng mất. Ví dụ nạp trùng dòng 12 và 18 nhưng mất dòng 10 và 20: số dòng, min, max, tổng (30 = 30) đều không đổi, kiểm tra cũ vẫn PASS. Tổng bình phương thì đổi (100 + 400 = 500 so với 144 + 324 = 468). Kiểm tra này rẻ (dưới 2 giây trên ~90 triệu dòng) nên chạy ở mọi suite. Kiểm tra tuyệt đối bằng đếm distinct (`RAW-DUP-02`, `FACT-DUP-01`) tốn vài chục giây nên chỉ chạy với `qa full`. Phép chia dùng `//` (chia nguyên, HUGEINT): phép `/` của DuckDB trả DOUBLE và mất chính xác khi tổng bình phương vượt 2^53.

### Chạy lại 16/12/2026 để kiểm tra mục 9 của báo cáo

Chạy lại toàn bộ trên cùng kho (dbt-core 1.12.8, duckdb 1.5.6), không đổi code dbt, Mage hay QA:

- `dbt build --full-refresh`: **151/151 PASS**, thành phần giống lượt 06/12; 1.434 s.
- `qa full` (log `run_20261216T134243Z`, không commit): **57 PASS, 0 FAIL, 1 NOT APPLICABLE**. Cả 58 kiểm tra có cùng trạng thái và cùng giá trị "Thực tế" với `run_20261206T144013Z`, trừ kích thước file kho (8,55 → 8,94 GB, do full-refresh làm file lớn thêm). Tổng 384 s; lâu nhất `RAW-DUP-02` 164 s, `FACT-DUP-01` 69 s, `STG-VAL-01` 62 s.
- 4 script kịch bản lỗi: 20/20, 49/49, 19/19, 20/20 PASS.

Kết luận: kết quả tái lập được; chỉ thời gian chạy khác vì phụ thuộc máy, nên báo cáo giữ số liệu của lượt 06/12.

### Kết quả 06/12/2026 sau #19, #27, #32, #35, #38

- `dbt build --full-refresh`: **151/151 PASS** (17 model, 3 seed, 1 snapshot, 7 unit test, 123 data test), 1.106 s.
- `e2e` (`dbt_select = dq_rules`): 6/6 bước completed, 166 s; bộ nạp đọc kỳ và mapping từ CSV, kiểm mapping khớp bảng raw rồi mới nạp.
- `qa full` trong container (log `run_20261206T144013Z.md`): **57 PASS, 0 FAIL, 1 NOT APPLICABLE**, 58 kiểm tra (thêm `PF-CFG-01`), mã thoát 0, 305 s.
- `test_project_config.py` 20/20; `test_ingest_edge_cases.py` 49/49 và `test_dbt_scenarios.py` 19/19 vẫn PASS sau khi sửa bộ nạp.
- Số liệu không đổi (Fact 85.745.246 dòng, doanh thu 2.475.529.050,41 USD). DQ15, DQ16 = 0 dòng; `dq_rule_violations` 384 dòng (16 Rule × 24 tháng); `dimdate` 763 dòng.
- `.\tasks.ps1 profile 10_profile_duplicates.sql 2024-03` quét đúng file 2024-03 (#38); tháng sai định dạng bị từ chối.

### Kết quả 06/12/2026 sau phần code của Vân (#4, #17, #18, #21, #24–#26, #30, #34, #37)

- `dbt build --full-refresh`: **136/136 PASS** (17 model, 1 seed, 1 snapshot, 4 unit test, 113 data test), 2.261 s.
- `qa full` trong container (log `run_20261206T135315Z.md`): **56 PASS, 0 FAIL, 1 NOT APPLICABLE**, mã thoát 0, 333 s.
- Script kịch bản của Vân: `test_ingest_edge_cases.py` 49/49, `test_dbt_scenarios.py` 19/19, `test_export_bi.py` 20/20 PASS.
- Số liệu không đổi (Fact 85.745.246 dòng, doanh thu 2.475.529.050,41 USD); DQ01 từ 562.182 thành 0.
- Sau khi đổi Dimension hoặc Rule phải chạy `dbt build --full-refresh -s fact_taxi_trips+`: Fact incremental không tự cập nhật khóa khi batch không đổi.

### Kết quả 04/12/2026 sau bảng Rule (#1, #2, #3, #9, #28, #29)

- `dbt build`: **124/124 PASS** (17 model, 1 seed, 1 snapshot, 2 unit test, 103 data test), 618 s. `assert_speed_rule_consistent_across_layers` mất 171 s vì quét staging cùng lúc với lúc dựng mart.
- Số liệu không đổi: Fact 85.745.246 dòng; doanh thu 2.475.529.050,41 USD; số chuyến có vận tốc hợp lệ ở mart 83.872.451. Chỉ cờ `is_speed_over_100mph` đổi từ 24.413 thành 24.361 dòng (trong Fact: 23.685 thành 23.637) vì staging giờ dùng cùng độ chính xác thời lượng với Fact.
- `qa all` trong container: 50 PASS, 0 FAIL, 6 NOT RUN (quét lớn), 1 NOT APPLICABLE, 39 s.

### Kết quả 04/12/2026 sau phần mart của Vân (#6, #7, #12)

- `e2e` build lại kho: 6 bước completed, 639 s. `dbt build` **107/107 PASS** (16 model, 1 snapshot, 90 test), 515 s; lâu nhất là `mart_hourly_activity` (436 s, 8.859.984 dòng).
- `qa full` trong container: **56 PASS, 0 FAIL, 1 NOT APPLICABLE** (`PF-COMPOSE-01`), thêm `OLAP-SCH-01`. Chạy 635 s vì Docker trên máy đang chạy song song một bộ Airflow chiếm nhiều CPU; lâu nhất là `FACT-DUP-01` (248 s) và `RAW-DUP-02` (142 s).
- **Kiểm thử âm tính `OLAP-SCH-01`:** mart thử thiếu cột `zone` ở `mart_hourly_activity` → FAIL đúng cột; `total_trips` kiểu HUGEINT ở `mart_trip_profile` → FAIL đúng cột; đủ cột → PASS.

### Kết quả 04/12/2026 sau #5 và #33

- `qa full` (chạy trên máy host): **56 PASS, 0 FAIL**: thêm `RAW-DUP-02`, `FACT-DUP-01`; `PF-COMPOSE-01` PASS vì chạy ngoài container. Khoảng 2-3 phút trên máy host; lâu nhất là `RAW-DUP-02`, `FACT-DUP-01`, `STG-VAL-01`.
- **Kiểm thử âm tính #33:** bảng thử có file A nạp trùng dòng 12, 18 và mất dòng 10, 20. Kiểm tra cũ (min/max/tổng) không phát hiện; `RAW-DUP-01` mới và `RAW-DUP-02` đều báo đúng file A.
- **Kiểm thử âm tính #5:** `DUCKDB_PATH` trỏ tới file không tồn tại → `PF-DB-CONNECT`, `SM-ALL` BLOCKED (bắt buộc), mã thoát 3; DuckDB đang bị tiến trình khác giữ khóa ghi → mã thoát 3; không có Docker CLI, suite `static` → chỉ `PF-COMPOSE-01` BLOCKED (không bắt buộc), mã thoát 2. Block `run_quality_checks` với mã 0, 1, 2, 3, 5: dừng ở 1, 3, 5; chạy tiếp ở 0, 2.

### Kết quả 18/11/2026 (24 tháng, ~90 triệu dòng)

- `.\tasks.ps1 qa full`: **53 PASS, 0 FAIL, 1 NOT APPLICABLE** (`PF-COMPOSE-01` trong container), ~32 s. Kiểm tra lâu nhất: `STG-VAL-01` ~15 s.
- **Kiểm thử âm tính:** bản sao chỉ có 2 tháng, cố ý nạp trùng 10 dòng file 2024-01 và xóa 1 dòng file 2024-02 → `RAW-DUP-01` FAIL đúng 2 file, `RAW-REC-03` FAIL, mã thoát 1 (lúc này chưa có `RAW-DUP-02`, thêm ngày 04/12/2026 ở #33). (`RAW-CMP-01` cũng FAIL vì bảng thử tạo bằng `CREATE TABLE AS` không giữ ràng buộc NOT NULL: đúng hành vi.)
- Bản mẫu được commit: `docs/test_plans_and_logs/runs/run_20261118T115030Z.*`.

## dbt test

| Nhóm | Vị trí | Nội dung chính |
|---|---|---|
| Staging | `models/staging/schema.yml`, `tests/staging/` | NOT NULL kiểm toán, khóa Zone, `relationships` (warn), số dòng khớp raw, `source_row_number` liên tục (min, max, tổng, tổng bình phương) |
| Dimension | `models/dds/dimensions/schema.yml`, `tests/dimensions/` | SK unique/not null, dòng Unknown, SCD2 hợp lệ (`assert_dim_location_scd2_valid`) |
| Fact | `models/dds/facts/schema.yml`, `tests/facts/` | NOT NULL, `relationships` đủ 11 khóa (#34), số dòng theo file khớp staging |
| OLAP | `models/olap_marts/schema.yml`, `tests/olap/` | NOT NULL, `accepted_values`, tháng KPI duy nhất, tổng mart khớp Fact, vận tốc tổng thể B1 trong ngưỡng |
| Rule chất lượng | `seeds/schema.yml`, `models/dq/schema.yml`, `tests/dq/` | Seed `dq_rules` (khóa, `rule_type` hợp lệ); Rule có ngưỡng phải có giá trị dương; mỗi cờ staging có đúng một Rule; ngưỡng vận tốc khớp giữa staging và mart; tập Rule `EXCLUDE_FROM_FACT` khớp đúng các cờ mà `is_valid_for_fact` dùng (`assert_fact_exclusion_matches_rules`, #19) |
| Cấu hình (#32, #35) | `seeds/schema.yml`, `tests/config/` | Seed `analysis_period` đúng 1 dòng, ngày 01, đầu ≤ cuối, `dim_date` phủ đúng kỳ (`assert_analysis_period_valid`); seed `raw_trip_column_mapping` khớp cột và kiểu của `raw.yellow_tripdata` thật (`assert_raw_mapping_matches_raw_table`) |
| Unit test (#9) | `models/staging/schema.yml` (`unit_tests`) | `ut_stg_rule_thresholds_default`, `ut_stg_rule_thresholds_changed`: cùng 5 chuyến giả lập, ngưỡng mặc định và ngưỡng đã đổi, cờ phải đổi theo |
| Unit test (#19, #27, #32) | `models/staging/schema.yml`, `models/dds/facts/schema.yml` | `ut_stg_null_and_negative_values`: NULL giá trị bắt buộc → DQ15, quãng đường âm → DQ16, số khách NULL/0/âm → DQ07, cờ không bao giờ NULL; `ut_stg_analysis_period_changed`: đổi kỳ trong seed giả lập thì cờ ngoài kỳ đổi theo; `ut_fact_passenger_negative`: số khách âm vào Fact thành 0, nhóm NONE |
| Unit test (#30, #37) | `models/dds/facts/schema.yml` | `ut_fact_unknown_split`: mã NULL → −2 Missing code, mã âm → −3 Unmapped code, mã lạ → dòng Unmapped riêng; `ut_fact_distance_group_bounds`: đúng mốc 2 và 5 dặm vào nhóm 2–5 miles, 5,00005 vào Over 5 |

Tổng cộng 7 unit test, 14 singular test (`dbt/tests/`) và 109 schema test (`schema.yml`).

`dbt build` toàn bộ (18/11/2026): 98/98 PASS, ~3 phút 12 giây (gồm build lại Fact từ đầu).

## Script kịch bản lỗi (`tests/test_*.py`)

Mỗi script tự tạo DuckDB tạm, giả lập tình huống lỗi rồi kiểm tra hệ thống phản ứng đúng; không sửa kho thật. Chạy trong container, kết quả đúng là dòng cuối `=== x/x PASS` (các dòng `[FAILED]` in ra giữa chừng là lỗi cố ý tạo):

| Script | Vấn đề | Số ca |
|---|---|---:|
| `test_project_config.py` | #32 kỳ phân tích, #35 mapping cột đọc từ CSV | 20 |
| `test_ingest_edge_cases.py` | #18, #24, #25, #26: tên file/tháng sai, lỗi giữa transaction, nạp lại sau lỗi, TLC đổi phiên bản, CSV khu vực hỏng | 49 |
| `test_dbt_scenarios.py` | #4, #34: nạp lại file 0 dòng hợp lệ, xóa file khỏi raw, đổi tên khu vực (SCD2) | 19 |
| `test_export_bi.py` | #17, #21: xuất Power BI cả bộ hoặc không gì cả, đóng gói zip (đọc kho thật ở chế độ chỉ đọc) | 20 |

```powershell
# thay tên file cho từng script; test_export_bi.py không chạy cùng lúc với pipeline hoặc dbt
docker compose exec -T mage python /home/src/tests/test_dbt_scenarios.py
```
