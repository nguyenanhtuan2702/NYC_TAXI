# Hướng dẫn chạy dự án NYC Taxi

Mọi lệnh chạy trong **PowerShell**, tại thư mục gốc của dự án.

## 0. Cần cài sẵn

- Git (không cần nếu dùng file zip nộp bài)
- Docker Desktop
- Power BI Desktop (chỉ cần khi xem dashboard)
- RAM từ 12 GB (container dùng tối đa 6 GB), ổ đĩa trống khoảng 25 GB, có mạng để tải image và 24 file dữ liệu

## 1. Lấy code (làm 1 lần)

Dùng file zip nộp bài (`05_Src.zip`): giải nén, mở PowerShell trong thư mục `FinalProject`, chạy lệnh dưới đây rồi sang bước 2, không cần Git. Lệnh này bỏ dấu "tải từ mạng" mà Windows gắn vào file; thiếu nó, `tasks.ps1` có thể bị chặn:

```powershell
Get-ChildItem -Recurse -Filter *.ps1 | Unblock-File
```

Máy chưa có code:

```powershell
git clone https://github.com/nguyenanhtuan2702/NYC_TAXI.git
```

```powershell
Set-Location NYC_TAXI
```

Máy đã có code, cập nhật bản mới nhất:

```powershell
git checkout main
```

```powershell
git pull origin main
```

## 2. Tạo file môi trường (làm 1 lần)

```powershell
Copy-Item .env.example .env
```

## 3. Mở Docker Desktop

Mở Docker Desktop, đợi biểu tượng chuyển sang **Engine running**.

## 4. Khởi động container

```powershell
.\tasks.ps1 up
```

Lần đầu mất vài phút để build image. Xong thì mở <http://localhost:6789> để vào giao diện Mage.

> Nếu máy **đã có image** `nyc-taxi-mage` (đã từng chạy `up`) mà lệnh đứng rất lâu ở bước build không in gì, thường là Docker đang tải lại image gốc của Mage (vài GB). Khi `requirements.txt`, `requirements-dbt.txt` và `Dockerfile` không đổi thì không cần build lại: bấm `Ctrl + C`, rồi khởi động bằng image có sẵn:
>
> ```powershell
> docker compose up -d --no-build
> ```

## 5. Chạy toàn bộ pipeline

```powershell
.\tasks.ps1 e2e
```

Lần đầu sẽ tải 24 file dữ liệu và build kho, mất khá lâu. Những lần sau, khi không có tháng mới, mất khoảng 10 phút (dbt dựng lại staging, Dimension, mart và chạy test). Đợi đến khi lệnh kết thúc.

> Nếu sau bước 4 pipeline đã **tự chạy** thì **không** chạy `e2e` nữa, chỉ đợi nó xong. Trường hợp này xảy ra khi lượt theo lịch hằng tháng (03:00 ngày 2) bị lỡ vì máy tắt: Mage chạy bù lượt đó ngay khi container khởi động.
> Xem tại <http://localhost:6789> > **Pipelines** > `nyc_taxi_e2e` > **Runs**, hoặc xem log:
>
> ```powershell
> .\tasks.ps1 logs mage
> ```
>
> Bấm `Ctrl + C` để thoát xem log.

## 6. Kiểm tra kết quả

```powershell
.\tasks.ps1 status
```

```powershell
.\tasks.ps1 qa smoke
```

## 7. Kiểm thử chất lượng dữ liệu (QA)

Bước này chỉ **đọc** dữ liệu, không sửa gì trong kho. Container phải đang chạy (bước 4) và pipeline phải chạy xong (bước 5).

Kiểm thử nhanh, khoảng vài giây:

```powershell
.\tasks.ps1 qa smoke
```

Kiểm thử đầy đủ, khoảng 5–7 phút. Nên chạy trước khi nộp bài hoặc chụp số liệu:

```powershell
.\tasks.ps1 qa full
```

Kết quả đúng: `PASS=57, FAIL=0, BLOCKED=0, NOT RUN=0, NOT APPLICABLE=1` (`PF-COMPOSE-01` luôn là NOT APPLICABLE khi chạy trong container).

Chạy dbt test (kiểm thử của từng model):

```powershell
.\tasks.ps1 dbt-test
```

Chạy 4 script kịch bản lỗi. Các script dùng DuckDB tạm, không sửa kho thật; `test_export_bi.py` chỉ đọc kho thật nên không chạy cùng lúc với pipeline hoặc dbt. Kết quả đúng ghi ở cuối mỗi lệnh:

```powershell
docker compose exec -T mage python /home/src/tests/test_project_config.py      # 20/20 PASS, vài giây
```

```powershell
docker compose exec -T mage python /home/src/tests/test_ingest_edge_cases.py   # 49/49 PASS
```

```powershell
docker compose exec -T mage python /home/src/tests/test_dbt_scenarios.py       # 19/19 PASS, 1-2 phút
```

```powershell
docker compose exec -T mage python /home/src/tests/test_export_bi.py           # 20/20 PASS
```

Các dòng `[FAILED]` in ra trong lúc chạy là lỗi **cố ý tạo ra** để kiểm tra; chỉ cần xem dòng cuối `=== x/x PASS`.

Kết quả QA in ra màn hình và được lưu ở `docs\test_plans_and_logs\runs\run_<thời điểm>.md`. Mở file `.md` mới nhất để xem chi tiết từng kiểm tra (cột **Bắt buộc**, **Trạng thái**, **Thực tế**):

```powershell
Get-ChildItem docs\test_plans_and_logs\runs\*.md | Sort-Object LastWriteTime | Select-Object -Last 1 | Invoke-Item
```

| Dòng "kết quả" | Mã thoát | Ý nghĩa | Cần làm |
|---|---:|---|---|
| `PASS` | 0 | Mọi kiểm tra đạt | Không |
| `PARTIAL` | 0 | Đạt, nhưng một số kiểm tra quét lớn chưa chạy (`NOT RUN`) | Chạy `.\tasks.ps1 qa full` nếu cần đủ |
| `WARN` | 2 | Chỉ có kiểm tra **không bắt buộc** bị BLOCKED (vd không có Docker CLI) | Không ảnh hưởng dữ liệu |
| `BLOCKED` | 3 | Có kiểm tra **bắt buộc** không chạy được, thường do file DuckDB đang bị khóa | Đợi pipeline xong / đóng DBeaver, rồi chạy lại |
| `FAIL` | 1 | Có kiểm tra sai | Xem dòng `FAIL:` in ra màn hình và file log, sửa rồi chạy lại `.\tasks.ps1 e2e` |

Trong pipeline `e2e`, bước QA chạy tự động trước khi xuất dữ liệu cho Power BI: gặp `FAIL` hoặc `BLOCKED` thì pipeline **dừng**, Power BI vẫn giữ dữ liệu cũ.

## 8. Mở dashboard Power BI

Power BI đọc các file Parquet trong `data\bi\`. Bước `e2e` (bước 5) đã tự xuất các file này; nếu chỉ chạy dbt bằng tay thì xuất lại trước:

```powershell
.\tasks.ps1 export-bi
```

1. Mở file [`powerbi/dashboard/NYC_Taxi_Dashboard.pbit`](powerbi/dashboard/NYC_Taxi_Dashboard.pbit) (template chính thức).
2. Ô `RepoFolder` nhập đường dẫn thư mục dự án, ví dụ `D:\NYC_TAXI`, hoặc `D:\FinalProject` nếu dùng file zip (không có `\` ở cuối).
3. Bấm **Load**.

Bản đồ cần file `powerbi\map_shapes\taxi_zone_centroids.csv` (có sẵn trong repo); nếu thiếu thì chạy `.\tasks.ps1 build-map`.

Sau mỗi lần chạy lại pipeline: trong Power BI bấm **Home > Refresh**. Không refresh trong lúc `export-bi` đang chạy. Chi tiết: [docs/guides/powerbi.md](docs/guides/powerbi.md).

## 9. Tắt container

```powershell
.\tasks.ps1 down
```

---

## Những lần chạy sau

```powershell
.\tasks.ps1 up
```

```powershell
.\tasks.ps1 e2e
```

```powershell
.\tasks.ps1 status
```

**Sau khi pull code có sửa Dimension, Fact, bảng Rule (`dbt/seeds/dq_rules.csv`) hoặc kỳ phân tích (`dbt/seeds/analysis_period.csv`):** `e2e` không đủ. Fact là bảng incremental, chỉ nạp lô dữ liệu mới, nên khóa và cờ của các dòng cũ không đổi theo, và không test nào báo lỗi. Dựng lại Fact và các mart (khoảng 20–25 phút; lệnh này chạy luôn toàn bộ dbt test, kết quả đúng là `PASS=151`), rồi chạy lại `e2e` để xuất Power BI:

```powershell
docker compose exec -T -w /home/src/dbt mage /opt/dbt/bin/dbt build --full-refresh --profiles-dir /home/src/dbt
```

## Các lệnh hay dùng

| Việc | Lệnh |
|---|---|
| Xem tất cả lệnh | `.\tasks.ps1 help` |
| Khởi động | `.\tasks.ps1 up` |
| Tắt | `.\tasks.ps1 down` |
| Xem container đang chạy | `.\tasks.ps1 ps` |
| Xem log | `.\tasks.ps1 logs` |
| Chạy toàn bộ pipeline | `.\tasks.ps1 e2e` |
| Chạy lại 1 tháng | `.\tasks.ps1 e2e '{"file_name": "yellow_tripdata_2025-03.parquet"}'` |
| Xem trạng thái lần chạy gần nhất | `.\tasks.ps1 status` |
| Tải trước 24 file dữ liệu | `.\tasks.ps1 download-raw` |
| Chỉ nạp Zone Lookup | `.\tasks.ps1 ingest-zones` |
| Chỉ nạp dữ liệu chuyến đi | `.\tasks.ps1 ingest` |
| Chỉ chạy dbt | `.\tasks.ps1 dbt-build` |
| Chạy dbt test | `.\tasks.ps1 dbt-test` |
| Kiểm thử nhanh | `.\tasks.ps1 qa smoke` |
| Kiểm thử đầy đủ | `.\tasks.ps1 qa full` |
| Chạy 4 script kịch bản lỗi | Xem bước 7 |
| Chạy truy vấn OLAP của báo cáo | `Get-Content -Raw -Encoding utf8 sql\olap\olap_queries.sql \| docker compose exec -T mage python /home/src/sql/run_sql.py` |
| Xuất dữ liệu cho Power BI | `.\tasks.ps1 export-bi` |
| Truy vấn DuckDB | `.\tasks.ps1 sql "show all tables"` |
| Xem dòng trùng của một tháng (#38) | `.\tasks.ps1 profile 10_profile_duplicates.sql 2024-03` |
| Đổi kỳ phân tích (#32) | Sửa `dbt/seeds/analysis_period.csv`, rồi chạy lệnh full-refresh ở trên và `.\tasks.ps1 e2e` |
| File nguồn đổi tên cột (#35) | Sửa cột `source_column` trong `dbt/seeds/raw_trip_column_mapping.csv` (không sửa code) |
| Mở terminal trong container | `.\tasks.ps1 shell` |

## Khi gặp lỗi

| Lỗi | Cách xử lý |
|---|---|
| `failed to connect to the docker API` | Mở Docker Desktop, đợi chạy xong rồi chạy lại lệnh |
| `container name "/nyc-mage" is already in use` | `docker rm -f nyc-mage` rồi `.\tasks.ps1 up` |
| `.\tasks.ps1 up` đứng lâu ở bước build | Xem ghi chú ở bước 4: `Ctrl + C`, rồi `docker compose up -d --no-build` |
| `Cwd must be an absolute path` khi chạy lệnh `docker compose exec -w /home/src/dbt ...` | Lệnh đang chạy trong Git Bash, nó đổi `/home/src/...` thành đường dẫn Windows. Chạy trong PowerShell |
| `running scripts is disabled on this system` | `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` rồi chạy lại |
| `tasks.ps1 is not digitally signed` | File lấy từ zip tải trên mạng: `Get-ChildItem -Recurse -Filter *.ps1 \| Unblock-File` rồi chạy lại |
| File DuckDB bị khóa (`Could not set lock`) | Pipeline đang chạy (xem bước 5) hoặc DBeaver đang mở file `.duckdb`: đợi pipeline xong / đóng DBeaver rồi chạy lại |
| Container bị tắt giữa chừng (`Exited (137)`) | Tắt bớt ứng dụng/container khác cho đủ RAM, rồi `.\tasks.ps1 up` và `.\tasks.ps1 e2e` |
| Pipeline lỗi | `.\tasks.ps1 status` xem lỗi, sửa xong chạy lại `.\tasks.ps1 e2e` |
| Pipeline dừng ở bước QA: `QA có kiểm tra bắt buộc bị BLOCKED` | Thường do file DuckDB đang bị tiến trình khác mở. Đóng DBeaver / đợi `dbt` chạy xong, rồi chạy lại `.\tasks.ps1 e2e` |
| Pipeline dừng ở bước QA: `QA có kiểm tra FAIL` | Chạy `.\tasks.ps1 qa full`, mở log mới nhất (bước 7) xem kiểm tra nào FAIL và cột "Thực tế"; báo người phụ trách tầng đó |
