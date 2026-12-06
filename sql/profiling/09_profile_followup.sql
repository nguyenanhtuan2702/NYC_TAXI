-- TRUY VẤN KIỂM TRA TRÊN BẢNG RAW


-- TRUY VẤN: các file nguồn có dòng đón ngoài kỳ phân tích
-- Kỳ đọc từ bảng control.analysis_period (#32; hiện 2024-01..2025-12, tức đón trước 01/01/2024
-- hoặc từ 01/01/2026 trở đi là ngoài kỳ)
SELECT
  source_file_name,         -- tên file nguồn
  count(*) AS so_dong       -- số dòng ngoài kỳ trong file đó
FROM raw.yellow_tripdata
WHERE tpep_pickup_datetime < (SELECT start_month FROM control.analysis_period)
   OR tpep_pickup_datetime >= (SELECT end_month + INTERVAL 1 MONTH FROM control.analysis_period)
                            -- chỉ giữ các dòng đón ngoài kỳ
GROUP BY 1    -- gom nhóm theo cột đầu tiên (source_file_name)
ORDER BY 1;   -- sắp xếp theo tên file


-- TRUY VẤN 3: top 5 giờ có nhiều chuyến "trả trước đón" nhất
-- Chỉ xét 2 file: tháng 11/2024 và tháng 11/2025
-- Chỉ xét các dòng có giờ trả sớm hơn giờ đón
SELECT
  -- Cắt giờ đón về đầu giờ (ví dụ 14:35:20 -> 14:00:00) để gom theo từng giờ
  date_trunc('hour', tpep_pickup_datetime) AS gio_don,
  -- Số dòng "trả trước đón" trong giờ đó
  count(*) AS so_dong
FROM raw.yellow_tripdata
WHERE source_file_name IN ('yellow_tripdata_2024-11.parquet','yellow_tripdata_2025-11.parquet')
  AND tpep_dropoff_datetime < tpep_pickup_datetime   -- giờ trả sớm hơn giờ đón
GROUP BY 1       -- gom nhóm theo gio_don
ORDER BY 2 DESC  -- sắp xếp theo so_dong (cột thứ 2) giảm dần: giờ nhiều nhất lên đầu
LIMIT 5;         -- chỉ lấy 5 dòng đầu