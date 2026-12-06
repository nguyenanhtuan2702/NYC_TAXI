# Hướng dẫn chạy dự án NYC Taxi

Mọi lệnh chạy trong **PowerShell**, tại thư mục gốc của dự án.

## 0. Cần cài sẵn

- Git
- Docker Desktop
- Power BI Desktop (chỉ cần khi xem dashboard)

## 1. Lấy code (làm 1 lần)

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

## 5. Chạy toàn bộ pipeline

```powershell
.\tasks.ps1 e2e
```

Lần đầu sẽ tải 24 file dữ liệu và build kho, mất khá lâu. Đợi đến khi lệnh kết thúc.

> Nếu sau bước 4 pipeline đã **tự chạy** (lượt theo lịch hằng tháng) thì **không** chạy `e2e` nữa, chỉ đợi nó xong.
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

Kiểm thử đầy đủ, khoảng 2–3 phút. Nên chạy trước khi nộp bài hoặc chụp số liệu:

```powershell
.\tasks.ps1 qa full
```

Chạy dbt test (kiểm thử của từng model):

```powershell
.\tasks.ps1 dbt-test
```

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

1. Mở file `powerbi\dashboard\NYC_Taxi_Dashboard.pbit`.
2. Ô `RepoFolder` nhập đường dẫn thư mục dự án, ví dụ `D:\NYC_TAXI` (không có `\` ở cuối).
3. Bấm **Load**.

Sau mỗi lần chạy lại pipeline: trong Power BI bấm **Home > Refresh**.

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

**Sau khi pull code có sửa Dimension, Fact, bảng Rule (`dbt/seeds/dq_rules.csv`) hoặc kỳ phân tích (`dbt/seeds/analysis_period.csv`):** `e2e` không đủ. Fact là bảng incremental, chỉ nạp lô dữ liệu mới, nên khóa và cờ của các dòng cũ không đổi theo, và không test nào báo lỗi. Dựng lại Fact và các mart (khoảng 40 phút), rồi chạy lại `e2e` để xuất Power BI:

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
| Kiểm thử riêng một tầng (`raw`, `stage`, `dimension`, `fact`, `olap`) | `docker compose exec -T mage python /home/src/tests/run_quality_tests.py --suite deep --scope fact` |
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
| `running scripts is disabled on this system` | `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` rồi chạy lại |
| File DuckDB bị khóa (`Could not set lock`) | Pipeline đang chạy (xem bước 5) hoặc DBeaver đang mở file `.duckdb`: đợi pipeline xong / đóng DBeaver rồi chạy lại |
| Container bị tắt giữa chừng (`Exited (137)`) | Tắt bớt ứng dụng/container khác cho đủ RAM, rồi `.\tasks.ps1 up` và `.\tasks.ps1 e2e` |
| Pipeline lỗi | `.\tasks.ps1 status` xem lỗi, sửa xong chạy lại `.\tasks.ps1 e2e` |
| Pipeline dừng ở bước QA: `QA có kiểm tra bắt buộc bị BLOCKED` | Thường do file DuckDB đang bị tiến trình khác mở. Đóng DBeaver / đợi `dbt` chạy xong, rồi chạy lại `.\tasks.ps1 e2e` |
| Pipeline dừng ở bước QA: `QA có kiểm tra FAIL` | Chạy `.\tasks.ps1 qa full`, mở log mới nhất (bước 7) xem kiểm tra nào FAIL và cột "Thực tế"; báo người phụ trách tầng đó |
