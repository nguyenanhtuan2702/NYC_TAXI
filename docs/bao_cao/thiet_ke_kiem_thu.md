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

<!-- BẢNG RUNNER QA -->

## 3. Bảng test case: dbt test

`dbt build` gồm **98 nút**: 16 model, 1 snapshot và **81 test** (75 schema test + 6 singular test). Lượt `dbt build` gần nhất (04/12/2026, trước khi sửa `assert_stg_trips_unique_source_row`): 98/98 PASS. Truy vấn của test đã sửa được chạy trực tiếp trên kho: trả 0 dòng (PASS), dưới 1 giây.

### 3.1. Schema test theo model

| Tầng | Model | unique | not_null | relationships | accepted_values |
|---|---|---:|---:|---:|---:|
| Staging | `stg_yellow_taxi_trips` | | 4 | 2 (mức cảnh báo) | |
| Staging | `stg_taxi_zone_lookup` | 1 | 2 | | |
| Dimension | `dim_date` | 2 | 2 | | |
| Dimension | `dim_time` | 1 | 1 | | |
| Dimension | `dim_location` | 1 | 6 | | |
| Dimension | `dim_vendor` | 2 | 2 | | |
| Dimension | `dim_payment_type` | 2 | 2 | | |
| Dimension | `dim_rate_code` | 2 | 2 | | |
| Dimension | `dim_passenger_group` | 2 | 2 | | |
| Dimension | `dim_distance_group` | 2 | 2 | | |
| Fact | `fact_taxi_trips` | | 9 | 7 | |
| OLAP | `mart_trips_daily` | | 6 | | |
| OLAP | `mart_hourly_activity` | | 3 | | 1 |
| OLAP | `mart_routes_monthly` | | 2 | | |
| OLAP | `mart_trip_profile` | | 3 | | |
| OLAP | `mart_monthly_kpi` | 1 | 1 | | |
| | **Tổng** | **16** | **49** | **9** | **1** |

### 3.2. Singular test

| Mã | Tầng | Kiểm tra | Kỳ vọng (PASS khi truy vấn trả 0 dòng) |
|---|---|---|---|
| `assert_stg_trips_match_raw` | Staging | Staging không lọc, không nhân bản dòng | Số dòng theo từng file của staging = raw |
| `assert_stg_trips_unique_source_row` | Staging | `source_row_number` đúng 1..N trong mỗi file | min = 1, max = N, tổng = N(N+1)/2, tổng bình phương = N(N+1)(2N+1)/6 |
| `assert_unknown_member_exists` | Dimension | Mỗi Dimension có thành viên Unknown | Đúng 1 dòng SK = −1 ở cả 8 Dimension |
| `assert_dim_location_scd2_valid` | Dimension | DimLocation SCD Type 2 hợp lệ | Mỗi LocationID: 1 bản hiện hành, ValidTo = 9999-12-31, các bản nối liền, bản đầu từ 1900-01-01, VersionNo liên tục |
| `assert_fact_matches_staging` | Fact | Fact giữ đúng các dòng hợp lệ | Số dòng Fact theo file = số dòng staging có `is_valid_for_fact` |
| `assert_olap_marts_reconcile_fact` | OLAP | Mart không mất, không nhân dòng | Tổng chuyến, hành khách bằng Fact; doanh thu lệch < 1 USD; `mart_hourly_activity` đủ 2 vai trò |

## 4. Kiểm thử âm tính

Kiểm tra bộ test có bắt được lỗi thật hay không, bằng cách cố ý tạo dữ liệu lỗi:

| Ngày | Tình huống cố ý tạo | Kỳ vọng | Kết quả |
|---|---|---|---|
| 18/11/2026 | Bản sao 2 tháng: nạp trùng 10 dòng file 2024-01, xóa 1 dòng file 2024-02 | `RAW-DUP-01`, `RAW-REC-03` FAIL, mã thoát 1 | Đúng như kỳ vọng (`RAW-CMP-01` cũng FAIL vì bảng thử tạo bằng `CREATE TABLE AS` không giữ NOT NULL) |
| 04/12/2026 | File thử nạp trùng dòng 12 và 18, mất dòng 10 và 20 (số dòng, min, max, tổng không đổi) | Kiểm tra cũ (min/max/tổng) bỏ sót; `RAW-DUP-01` mới và `RAW-DUP-02` phát hiện | Kiểm tra cũ PASS (bỏ sót); `RAW-DUP-01`, `RAW-DUP-02` báo đúng file lỗi |
| 04/12/2026 | `DUCKDB_PATH` trỏ tới file không tồn tại | `PF-DB-CONNECT`, `SM-ALL` BLOCKED (bắt buộc), mã thoát 3 | Đúng như kỳ vọng |
| 04/12/2026 | Một tiến trình khác giữ khóa ghi file DuckDB | BLOCKED bắt buộc, mã thoát 3 | Đúng như kỳ vọng |
| 04/12/2026 | Không có Docker CLI, suite `static` | Chỉ `PF-COMPOSE-01` BLOCKED (không bắt buộc), mã thoát 2 | Đúng như kỳ vọng |
| 04/12/2026 | Block QA của pipeline nhận mã 0, 1, 2, 3, 5 | Dừng ở 1, 3, 5; chạy tiếp ở 0, 2 | Đúng như kỳ vọng |

## 5. Kết quả chạy

<!-- KẾT QUẢ -->
