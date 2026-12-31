# NYC Yellow Taxi Data Warehouse

Kho dữ liệu và dashboard cho **NYC Yellow Taxi Trip Records 2024–2025** (24 file Parquet, khoảng 90 triệu chuyến đi). Dữ liệu đi qua một pipeline ELT chạy theo lịch: Mage nạp file nguồn vào DuckDB, dbt dựng Staging, Dimension/Fact (Star Schema) và OLAP mart, cuối cùng Power BI đọc mart đã xuất ra Parquet.

Repository: <https://github.com/nguyenanhtuan2702/NYC_TAXI>. Hướng dẫn chạy từng bước: [HUONG_DAN_CHAY.md](HUONG_DAN_CHAY.md).

## Kiến trúc

```text
TLC Parquet (theo tháng) + Taxi Zone Lookup (CSV)
        │  Mage: tải file, kiểm tra schema, nạp mỗi file trong một transaction
        ▼
DuckDB  raw.yellow_tripdata, raw.taxi_zone_lookup, control.etl_control, control.source_file_meta
        │  dbt (dbt-duckdb)
        ├─► dq.*, control.* seed cấu hình: bảng Rule DQ01–DQ16 (dq), kỳ phân tích và mapping cột (control);
        │                   dq.dq_rule_violations thống kê vi phạm theo Rule × tháng
        ├─► stage.*        view: đặt tên, cột dẫn xuất, cờ chất lượng is_*
        ├─► snapshots.*    SCD Type 2 cho Taxi Zone
        ├─► dds.dim* (8) + dds.facttaxitrip      Star Schema, Fact incremental
        └─► olap.mart_* (5)                       mart tổng hợp cho báo cáo
        │  export_bi.py
        ▼
data/bi/*.parquet  ──►  Power BI (dashboard 7 trang)
```

Repository có cấu hình Mage trigger `monthly_e2e` ở trạng thái `active` trong `mage/pipelines/nyc_taxi_e2e/triggers.yaml`, lịch 03:00 ngày 2 hằng tháng (giờ Việt Nam), kèm retry, timeout và callback cảnh báo. Đây là cấu hình trong checkout, không chứng minh Mage đang chạy; lịch chỉ thực thi khi Docker và Mage hoạt động. Nếu đúng giờ hẹn máy đang tắt, Mage tạo lượt bù khi container khởi động lại (lượt của 01/12/2026 đã chạy bù lúc bật container ngày 04/12/2026). Checkout hiện không có `.github/workflows/`, vì vậy không có GitHub Actions CI workflow được cấu hình.

| Thành phần | Công nghệ | Vai trò |
|---|---|---|
| Orchestration, ingestion | Mage 0.9.79 (Docker) | Pipeline nạp dữ liệu và pipeline end-to-end theo lịch |
| Kho dữ liệu | DuckDB 1.5 (một file `data/warehouse/nyc_taxi.duckdb`) | Lưu `raw`, `stage`, `dds`, `olap` |
| Transform, test | dbt-core 1.12 + dbt-duckdb 1.11 (venv riêng `/opt/dbt` trong container) | Staging, snapshot SCD2, Dimension/Fact, OLAP mart và dbt tests |
| Kiểm tra chất lượng | `tests/run_quality_tests.py` (chỉ đọc) | Đối chiếu xuyên tầng `raw → stage → dds → olap` |
| Báo cáo | Power BI Desktop | [`powerbi/dashboard/NYC_Taxi_Dashboard.pbit`](powerbi/dashboard/NYC_Taxi_Dashboard.pbit) là template chính thức; PBIP/PBIR chỉ dùng tạm để chỉnh sửa cục bộ, không lưu trên Git |
| CI | Không có `.github/workflows/` trong checkout | dbt tests và runner QA là các bước của Mage pipeline, không phải GitHub Actions |

## Kết quả

| Chỉ số | Giá trị |
|---|---|
| Dòng `raw` (24 tháng) | 89.892.322 |
| Dòng Fact hợp lệ | 85.745.246 (95,39%) |
| Khóa Unknown (`-1`) trong Fact | 0 |
| Doanh thu trong Fact, khớp ở cả 5 mart | 2.475.529.050,41 USD |
| `dbt build --full-refresh` | 151/151 PASS: 17 model, 3 seed, 1 snapshot, 123 data test (109 schema + 14 singular), 7 unit test |
| Runner QA `full` | 57 PASS, 0 FAIL, 0 BLOCKED, 1 NOT APPLICABLE (`PF-COMPOSE-01`); log [`run_20261206T144013Z.md`](docs/test_plans_and_logs/runs/run_20261206T144013Z.md) |
| 4 script kịch bản lỗi | 108/108 PASS (20 + 49 + 19 + 20) |
| Pipeline `nyc_taxi_e2e` khi không có tháng mới | khoảng 10 phút (dbt dựng lại staging, Dimension, mart và chạy test); 2–3 phút nếu giới hạn `dbt_select` |

Số liệu trên lấy theo lượt nghiệm thu ngày 06/12/2026, cũng là lượt báo cáo trích dẫn. Lượt chạy lại ngày 16/12/2026 trên cùng kho cho kết quả và số liệu giống hệt; chỉ thời gian chạy khác vì phụ thuộc máy (dbt build 1.106 s → 1.434 s, QA full 305 s → 384 s).

## Yêu cầu

- Windows với PowerShell, Git, Docker Desktop.
- RAM từ 12 GB (container Mage giới hạn 6 GB).
- Ổ đĩa: Parquet nguồn khoảng 1,5 GB; file DuckDB vài GB (DuckDB không tự thu hồi chỗ của dòng đã xóa khi nạp lại, xem [ingestion.md](docs/guides/ingestion.md#lưu-ý)).
- Power BI Desktop để mở dashboard.

Không cần cài Python, dbt hay DuckDB trên máy: mọi thứ chạy trong container.

## Bắt đầu nhanh

Nếu dùng file zip nộp bài (`05_Src.zip`): giải nén, mở PowerShell trong thư mục `FinalProject`, chạy `Get-ChildItem -Recurse -Filter *.ps1 | Unblock-File` (bỏ chặn file tải từ mạng), rồi bỏ qua hai lệnh `git clone`, `Set-Location` dưới đây.

```powershell
git clone https://github.com/nguyenanhtuan2702/NYC_TAXI.git
Set-Location NYC_TAXI

.\tasks.ps1 up          # build image, khởi động Mage (http://localhost:6789)
.\tasks.ps1 e2e         # nạp 24 tháng -> dbt build -> QA -> xuất Parquet cho Power BI
.\tasks.ps1 status      # lần chạy thành công gần nhất, cảnh báo gần đây
```

Lần chạy đầu tải 24 file Parquet từ TLC và build Fact từ đầu, nên lâu hơn nhiều so với các lượt sau. `.env` không bắt buộc: mọi biến (`DUCKDB_*`, `RAW_DATA_DIR`) có mặc định trong `docker-compose.yml`. Muốn nhận cảnh báo qua Slack/Discord/Teams thì sao chép `.env.example` thành `.env` và đặt `ALERT_WEBHOOK_URL`.

Trước khi refresh, chạy `.\tasks.ps1 export-bi` để tạo các file Parquet trong `data/bi/` và bảo đảm `powerbi/map_shapes/taxi_zone_centroids.csv` có mặt (nếu thiếu, chạy `.\tasks.ps1 build-map`). Mở template chính thức [`powerbi/dashboard/NYC_Taxi_Dashboard.pbit`](powerbi/dashboard/NYC_Taxi_Dashboard.pbit) bằng Power BI Desktop, đặt parameter `RepoFolder` thành đường dẫn repository thực tế trên máy (không có dấu `\` ở cuối), rồi chọn **Home > Refresh**. PBIP/PBIR chỉ là định dạng trung gian chỉnh sửa cục bộ, không commit lên Git. Bản `.pbit` ngày 26/12/2026 đã được refresh và đối chiếu thủ công với truy vấn SQL (14/14 PASS, bảng 9.2.6 của báo cáo). Chi tiết: [docs/guides/powerbi.md](docs/guides/powerbi.md).

## Lệnh thường dùng

| Lệnh | Việc làm |
|---|---|
| `.\tasks.ps1 help` | Danh sách đầy đủ |
| `.\tasks.ps1 up` / `down` / `ps` / `logs` / `shell` | Quản lý container |
| `.\tasks.ps1 e2e ['{"file_name": "..."}']` | Pipeline end-to-end qua scheduler Mage (có retry, cảnh báo) |
| `.\tasks.ps1 e2e-direct` | Chạy thẳng bằng `mage run` (không retry, không cảnh báo) |
| `.\tasks.ps1 status` | Lần chạy thành công gần nhất, cảnh báo lỗi gần đây |
| `.\tasks.ps1 download-raw` | Tải trước 24 file Parquet (tùy chọn, pipeline tự tải) |
| `.\tasks.ps1 ingest-zones`, `.\tasks.ps1 ingest [file \| ALL \| JSON]` | Chỉ nạp dữ liệu vào `raw` |
| `.\tasks.ps1 dbt-build [selector]`, `dbt-test [selector]` | `dbt build` / `dbt test` trong container, vd `dbt-build fact_taxi_trips` |
| `.\tasks.ps1 qa [smoke\|deep\|all\|full]` | Runner QA chỉ đọc |
| `.\tasks.ps1 export-bi`, `build-map` | Xuất OLAP mart + Dimension ra `data/bi/*.parquet`; dựng lại file bản đồ |
| `.\tasks.ps1 sql "<câu SQL>"` | Truy vấn DuckDB chỉ đọc |
| `.\tasks.ps1 profile <file.sql> [YYYY-MM]` | Chạy truy vấn profiling trong `sql/profiling/` |
| `.\tasks.ps1 prune-branches` | Xóa nhánh local đã bị xóa trên remote |

Dựng lại Fact và mart (sau khi đổi Dimension, bảng Rule hoặc kỳ phân tích) không có lệnh tắt, dùng lệnh gốc:

```powershell
docker compose exec -T -w /home/src/dbt mage /opt/dbt/bin/dbt build --full-refresh --profiles-dir /home/src/dbt
```

DuckDB chỉ cho một tiến trình ghi: không chạy pipeline Mage và `dbt build` cùng lúc, đóng Power BI/DBeaver nếu chúng đang mở file `.duckdb`.

## Tài liệu

| Bước | Hướng dẫn |
|---|---|
| Nạp dữ liệu nguồn vào `raw` | [docs/guides/ingestion.md](docs/guides/ingestion.md) |
| Staging, cờ chất lượng, profiling | [docs/guides/staging.md](docs/guides/staging.md) |
| Dimension (gồm SCD2 cho Location) | [docs/guides/dimension.md](docs/guides/dimension.md) |
| Fact | [docs/guides/fact.md](docs/guides/fact.md) |
| OLAP mart | [docs/guides/olap.md](docs/guides/olap.md) |
| Kiểm thử (dbt test, runner QA, script kịch bản lỗi) | [docs/guides/testing.md](docs/guides/testing.md) |
| Pipeline end-to-end, lịch, cảnh báo | [docs/guides/pipeline.md](docs/guides/pipeline.md) |
| Power BI | [docs/guides/powerbi.md](docs/guides/powerbi.md) |
| Truy vấn OLAP của báo cáo (A1–A8, B1–B5) | [sql/olap/olap_queries.sql](sql/olap/olap_queries.sql) |
| Mô hình dữ liệu (business event, Star Schema, câu hỏi phân tích) | Báo cáo đồ án, mục 3; từ điển dữ liệu: [docs/bao_cao/metadata.md](docs/bao_cao/metadata.md) |
| Tài liệu cho báo cáo: khảo sát dữ liệu, metadata, thiết kế kiểm thử | [docs/bao_cao/](docs/bao_cao/) |

## Cấu trúc repository

```text
.
├── README.md, HUONG_DAN_CHAY.md
├── Dockerfile, docker-compose.yml, requirements.txt, requirements-dbt.txt
├── tasks.ps1                 # lệnh thường dùng
├── data/
│   ├── download_raw.ps1      # tải trước Parquet (tùy chọn, pipeline tự tải)
│   ├── reference/            # Taxi Zone Lookup, ranh giới khu vực
│   ├── raw/, warehouse/, bi/ # Parquet nguồn, file DuckDB, Parquet cho Power BI (không commit)
├── mage/                     # pipelines ingest_zone_lookup, ingest_yellow_trips, nyc_taxi_e2e; custom/, callbacks/, utils/
├── dbt/                      # models/{staging,dds,olap_marts}, snapshots/, macros/, tests/
├── sql/
│   ├── ddl/                  # DDL raw/control (block nạp tự chạy)
│   ├── profiling/            # truy vấn đo lỗi dữ liệu nguồn
│   ├── olap/olap_queries.sql # truy vấn OLAP của báo cáo
│   └── run_sql.py            # chạy SQL chỉ đọc (dùng cho tasks.ps1 sql/profile)
├── tests/                    # run_quality_tests.py (runner QA) + 4 script kịch bản lỗi test_*.py
├── powerbi/                  # scripts/, queries/ (Power Query), dax/, map_shapes/, theme/, dashboard/*.pbit
└── docs/                     # guides/, bao_cao/, test_plans_and_logs/
```

Không commit: `data/raw`, `data/warehouse`, `data/bi`, `.env`, file `.pbix` (khoảng 125 MB, có dữ liệu) và project PBIP/PBIR trung gian. PBIT template chính thức được lưu tại [`powerbi/dashboard/NYC_Taxi_Dashboard.pbit`](powerbi/dashboard/NYC_Taxi_Dashboard.pbit).

## Quy trình Git

Mọi thay đổi đưa lên repo [nguyenanhtuan2702/NYC_TAXI](https://github.com/nguyenanhtuan2702/NYC_TAXI): tạo nhánh từ `main` mới nhất → commit → push → mở Pull Request vào `main` trên GitHub → merge.

```powershell
git checkout main; git pull --ff-only
git checkout -b feat/<pham-vi>
git add <file>; git commit -m "feat(<scope>): <mô tả>"
git push -u origin feat/<pham-vi>

# sau khi merge
git checkout main; git pull --ff-only; .\tasks.ps1 prune-branches
```

Quy ước commit: `<type>(<scope>): <mô tả ngắn>`, type thường dùng `feat`, `fix`, `docs`, `test`, `chore`, `refactor`; scope như `mage`, `dbt`, `fact`, `olap`, `powerbi`, `pipeline`, `docs`. Đây là hướng dẫn Git/PR, không phải quy trình CI/CD tự động; hiện không có GitHub Actions workflow trong checkout.
