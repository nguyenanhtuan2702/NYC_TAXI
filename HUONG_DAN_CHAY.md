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

## 7. Mở dashboard Power BI

1. Mở file `powerbi\dashboard\NYC_Taxi_Dashboard.pbit`.
2. Ô `RepoFolder` nhập đường dẫn thư mục dự án, ví dụ `D:\NYC_TAXI` (không có `\` ở cuối).
3. Bấm **Load**.

Sau mỗi lần chạy lại pipeline: trong Power BI bấm **Home > Refresh**.

## 8. Tắt container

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
| Xuất dữ liệu cho Power BI | `.\tasks.ps1 export-bi` |
| Truy vấn DuckDB | `.\tasks.ps1 sql "show all tables"` |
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
