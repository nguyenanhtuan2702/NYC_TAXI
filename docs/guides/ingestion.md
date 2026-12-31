# Ingestion: Source → DuckDB (`raw`)

Bước đầu của pipeline: lấy dữ liệu nguồn và nạp nguyên trạng vào DuckDB. Làm sạch và đổi kiểu dữ liệu thuộc tầng staging (dbt), không làm ở đây.

## Nguồn và đích

| Nguồn | Pipeline Mage | Bảng đích |
|---|---|---|
| `data/reference/taxi_zone_lookup.csv` (265 khu vực) | `ingest_zone_lookup` | `raw.taxi_zone_lookup` |
| Yellow Taxi Parquet theo tháng, 2024-01 → 2025-12, tải từ `https://d37ci6vzurychx.cloudfront.net/trip-data/` | `ingest_yellow_trips` | `raw.yellow_tripdata` |
| (mọi lần nạp) | cả hai | `control.etl_control` |

File DuckDB: `data/warehouse/nyc_taxi.duckdb` (trong container: `/home/src/data/warehouse/nyc_taxi.duckdb`). DDL ở `sql/ddl/`; mỗi lần chạy, block nạp tự chạy các file này (đều `IF NOT EXISTS`), nên không cần tạo bảng thủ công.

## Chạy

Container phải đang chạy (`.\tasks.ps1 up`).

```powershell
.\tasks.ps1 ingest-zones                                   # Zone Lookup
.\tasks.ps1 ingest yellow_tripdata_2024-01.parquet         # một tháng
.\tasks.ps1 ingest                                         # ALL: mọi tháng chưa nạp thành công
.\tasks.ps1 ingest '{"file_name":"ALL","year":2024}'       # theo năm
.\tasks.ps1 ingest '{"file_name":"ALL","start_month":"2024-03","end_month":"2024-06"}'
.\tasks.ps1 ingest '{"file_name":"ALL","use_lset":true}'   # bắt đầu từ LSET
```

Hoặc trên giao diện Mage (<http://localhost:6789>): mở pipeline, chỉnh biến, bấm ▶ ở block cuối. Đổi biến trên giao diện sẽ sửa `mage/pipelines/*/metadata.yaml`; không commit thay đổi đó.

### Biến của `ingest_yellow_trips`

| Biến | Ví dụ | Ý nghĩa |
|---|---|---|
| `file_name` | `yellow_tripdata_2024-01.parquet` | Chỉ nạp file này (luôn nạp lại, kể cả đã SUCCESS). Tháng phải có thật (01–12) và trong kỳ phân tích (`dbt/seeds/analysis_period.csv`, hiện 2024-01..2025-12), nếu không thì báo lỗi |
| `file_name` | `ALL` (mặc định) | Xét các tháng 2024–2025, bỏ qua file có lượt nạp **gần nhất** là SUCCESS |
| `year` | `2024` | Chỉ xét một năm (2024 hoặc 2025; năm khác báo lỗi) |
| `start_month`, `end_month` | `2024-03` | Khoảng tháng, đúng dạng `YYYY-MM` (`2024-3` bị từ chối). Khoảng ngược hoặc tập chọn rỗng báo lỗi, không kết thúc "thành công với 0 file" |
| `use_lset` | `true` | Bắt đầu từ LSET (tháng cuối của dãy tháng liên tục đã nạp thành công từ 2024-01) |
| `check_source_updates` | `true` (mặc định) | Chế độ `ALL`: với file đã SUCCESS, gửi `HEAD` lên TLC, so ETag/kích thước với `control.source_file_meta`. Kết quả `CHANGED` (tải và nạp lại), `UNCHANGED` (bỏ qua) hoặc `UNVERIFIED` (HEAD lỗi/thiếu bằng chứng: giữ bản đã nạp nhưng liệt kê riêng ở tổng kết) |
| `force_download` | `true` | Tải lại từ TLC vào file tạm rồi mới nạp; bản local cũ chỉ bị thay sau khi bản mới nạp xong |

## Cách hoạt động

1. **Tải file**: nếu `data/raw/<file>` chưa có (hoặc `force_download`) thì tải vào `<file>.tmp`, kiểm đủ `Content-Length`, đọc thử bằng `read_parquet`; thử lại 3 lần (chờ 3s, 6s). HTTP 403/404 (tháng nguồn chưa phát hành) dừng ngay, không thử lại. Bản local cũ chỉ bị thay **sau khi** dữ liệu từ bản mới đã commit, nên tải lỗi không làm mất bản cũ.
2. **Tất cả hoặc không (#18)**: một transaction gồm `DELETE` các dòng cũ của file, `INSERT ... SELECT FROM read_parquet(...)`, ghi log `SUCCESS` vào `control.etl_control` và ghi phiên bản nguồn vào `control.source_file_meta`. Lỗi ở bất kỳ bước nào (kể cả số dòng nạp khác số dòng đọc) thì `ROLLBACK` cả bốn; log `FAILED` ghi riêng **sau** rollback. Dữ liệu raw, log và phiên bản nguồn không bao giờ lệch nhau. Chạy lại một file không tạo dòng trùng. `ingest_zone_lookup` cũng ghi log SUCCESS trong cùng transaction với dữ liệu.

**Kiểm tra Zone Lookup trước khi ghi (#26):** `export_zone_lookup.validate_zone_lookup` chặn các lỗi sau:
- file rỗng, hoặc chỉ có header;
- thiếu cột `LocationID` / `Borough` / `Zone` / `service_zone`;
- `LocationID` trống, không phải số nguyên dương, hoặc trùng;
- `Borough` hoặc `Zone` chỉ toàn khoảng trắng.

Khi gặp lỗi: ghi log `FAILED` kèm tên file và lý do (`VALIDATION taxi_zone_lookup.csv: ...`), pipeline báo lỗi, và `raw.taxi_zone_lookup` **giữ nguyên bản tốt gần nhất**. Lỗi ngay ở bước đọc cũng có log: loader `load_zone_lookup` tự ghi `FAILED` (`READ taxi_zone_lookup.csv (...): FileNotFoundError / ParserError ...`) rồi báo lỗi. Các lỗi này gồm thiếu file, CSV hỏng (số cột lệch, dấu nháy hở) và lỗi mã hóa. Chữ `N/A` trong nguồn được giữ nguyên (`keep_default_na=False`). dbt test `assert_zone_lookup_valid` là lớp chặn thứ hai ở staging. Ca kiểm thử nằm trong `tests/test_ingest_edge_cases.py`.
3. **Khớp cột theo tên, không phân biệt hoa thường** (`VendorID` → `vendor_id`, `Airport_fee` → `airport_fee`). Danh sách cột lấy từ **file cấu hình** `dbt/seeds/raw_trip_column_mapping.csv` (#35), không viết trong code Python (xem mục "Cấu hình" bên dưới).
   - **Kiểm tra schema drift:** file thiếu một cột bắt buộc thì lần nạp **FAILED**, log ghi danh sách cột hiện có, không nạp NULL âm thầm.
   - Chỉ cột có `required_from_month` trong mapping được phép thiếu ở các file trước tháng đó (khi đó nạp NULL). Hiện chỉ có `cbd_congestion_fee` (từ 2025-01).
   - Cột lạ trong file chỉ in `[SCHEMA WARN]`, không được nạp.
   - Đã kiểm tra: 24 file thật đều qua. File giả đổi tên `tip_amount` thì bị chặn.
4. **Phiên bản nguồn (#24):** nạp thành công thì lưu vào `control.source_file_meta` ETag, Content-Length, Last-Modified lấy từ header của **chính lượt tải** (không phải một lần HEAD khác), kèm `evidence` (`DOWNLOAD`, `LOCAL_FILE` khi nạp từ file có sẵn và chỉ biết kích thước, `HEAD_SIZE_MATCH` khi ghi mốc ban đầu theo kích thước), `local_size`, `last_check_status`, `last_checked_at`. HEAD lỗi không bao giờ được coi là "nguồn không đổi": kết quả là `UNVERIFIED`.
5. **Cột kiểm toán**: `source_file_name`, `source_row_number` (thứ tự dòng trong file, từ 1), `batch_id`, `load_datetime`.
6. **Log**: mỗi file một dòng trong `control.etl_control` (`rows_read`, `rows_loaded`, `status`, `error_message`, thời gian).

`batch_id` có dạng `YYYYMMDDHHMMSS` và luôn lớn hơn `batch_id` lớn nhất đã ghi trong log. Fact incremental dựa vào điều này.

**File đã xong và LSET (#24)** tính theo lượt nạp **gần nhất** của từng file (`control_id` lớn nhất): chuỗi SUCCESS → FAILED làm file trở lại "chưa xong" và được nạp lại ở lượt `ALL` sau.

**Chờ nạp lại bản mới (#24):** khi phát hiện nguồn đổi (`CHANGED`), loader ghi `last_check_status = 'CHANGED'` vào `control.source_file_meta` trước khi tải. Nếu tải bản mới lỗi, dấu này còn nguyên; lượt chạy sau thấy dấu thì **bắt buộc tải lại** (kể cả khi HEAD lỗi), không nạp lại bản local cũ rồi báo SUCCESS. Dấu chỉ mất khi nạp thành công từ bản tải mới.

## Cấu hình (#32, #35)

Hai file CSV trong `dbt/seeds/` là nguồn duy nhất. Bộ nạp đọc thẳng file (`mage/utils/project_config.py`) vì bước nạp chạy trước dbt; `dbt build` nạp chúng thành bảng `control.analysis_period` và `control.raw_trip_column_mapping` để SQL và báo cáo dùng.

| File | Nội dung | Ai đọc |
|---|---|---|
| `analysis_period.csv` | Kỳ phân tích: `start_month`, `end_month` (ngày 01, cả hai tháng được tính). Hiện `2024-01-01`, `2025-12-01` | Bộ nạp (tháng được nạp, kiểm tên file), staging (Rule DQ02, `is_valid_for_fact`), `dim_date`, runner QA, `data\download_raw.ps1`, truy vấn profiling 02, 09, 10 |
| `raw_trip_column_mapping.csv` | Mỗi cột của `raw.yellow_tripdata`: tên cột trong Parquet (`source_column`), kiểu DuckDB, `required_from_month` (để trống: luôn bắt buộc) | Bộ nạp (dựng câu INSERT, kiểm schema drift) |

- **Đổi kỳ phân tích:** sửa `analysis_period.csv`, rồi chạy `dbt build --full-refresh` (Fact phải dựng lại) và `.\tasks.ps1 e2e`.
- **File nguồn đổi tên cột** (vd TLC đổi `VendorID`): sửa `source_column` trong mapping, không sửa code.
- **Thêm cột mới:** thêm dòng vào mapping **và** cột vào `sql/ddl/02_create_raw.sql` (với kho đã có, thêm bằng `ALTER TABLE`). Mapping lệch bảng raw thì bộ nạp dừng trước khi nạp, test dbt `assert_raw_mapping_matches_raw_table` và kiểm tra QA `PF-CFG-01` cũng báo.
- File cấu hình sai (nhiều dòng, không phải ngày đầu tháng, kiểu lạ, cột trùng, tên cột có ký tự lạ) thì bộ nạp báo lỗi rõ ràng ngay lúc khởi động. Ca kiểm thử: `docker compose exec -T mage python /home/src/tests/test_project_config.py`.

**Script tải phụ** `data\download_raw.ps1` (đọc kỳ từ `analysis_period.csv`): tải vào `.tmp`, kiểm kích thước rồi mới thay; `-Force` để tải lại cả file đã có; cuối lượt in tổng kết và thoát mã 1 nếu còn file lỗi.

**Ca kiểm thử** #18, #24, #25 (DuckDB tạm, không gọi mạng): `docker compose exec -T mage python /home/src/tests/test_ingest_edge_cases.py`.

## Kiểm tra

```powershell
.\tasks.ps1 sql "select source_file_name, rows_read, rows_loaded, status, batch_id from control.etl_control order by control_id"
.\tasks.ps1 sql "select source_file_name, count(*) from raw.yellow_tripdata group by 1 order by 1"
```

Đối chiếu với file nguồn:

```powershell
.\tasks.ps1 sql "select regexp_extract(filename, '[^/]+$') f, count(*) from read_parquet('/home/src/data/raw/*.parquet', filename=true, union_by_name=true) group by 1 order by 1"
```

## Lưu ý

- **Một tiến trình ghi**: DuckDB khóa file khi ghi. Nếu file đang bị khóa (dbt, DBeaver, Power BI, một lượt Mage khác), block thử kết nối lại 5 lần (chờ 2, 4, 8, 16s) rồi báo lỗi. `.\tasks.ps1 sql` mở chế độ chỉ đọc nhưng vẫn không mở được khi có tiến trình đang ghi.
- **Dung lượng**: mỗi tháng khoảng 48–56 MB Parquet và ~3–3,5 triệu dòng. Đo ngày 16/11/2026: file DuckDB 336 MB sau 3 tháng (có 2 lần nạp lại), tức khoảng 100 MB/tháng cho riêng raw. Kho đủ 24 tháng (raw, Fact, mart) chiếm khoảng 6–9 GB, tùy số lần nạp lại và dựng lại. DuckDB không tự thu hồi chỗ của dòng đã xóa khi nạp lại; muốn thu gọn thì chép sang file mới (`ATTACH 'moi.duckdb' AS m; COPY FROM DATABASE nyc_taxi TO m;`).
- **Tên file** phải đúng dạng `yellow_tripdata_YYYY-MM.parquet` với tháng 01–12 trong kỳ phân tích (`analysis_period.csv`, hiện 2024-01..2025-12); tên khác bị từ chối.
- Nạp lại một tháng đã có trong Fact sẽ tạo `batch_id` mới, nên lượt `dbt build` sau sẽ xóa dòng cũ của file đó trong Fact rồi chèn lại, không bị trùng.
