-- XEM CÁC NHÓM DÒNG TRÙNG (nhóm lặp nhiều nhất lên đầu)
-- Chỉ quét một file nguồn (một tháng). Chọn tháng bằng tham số, không cần sửa file (#38):
--   .\tasks.ps1 profile 10_profile_duplicates.sql 2024-03
-- tasks.ps1 thêm `SET VARIABLE month = '2024-03';` vào đầu truy vấn. Không truyền tháng thì quét
-- tháng đầu của kỳ phân tích (bảng control.analysis_period, hiện 2024-01).
SET VARIABLE f = 'yellow_tripdata_'
    || coalesce(getvariable('month'), strftime((SELECT start_month FROM control.analysis_period), '%Y-%m'))
    || '.parquet';

-- File đang quét và số dòng của nó trong raw (0 dòng: tháng chưa được nạp hoặc gõ sai tháng).
SELECT getvariable('f') AS file_dang_quet, count(*) AS so_dong_trong_raw
FROM raw.yellow_tripdata
WHERE source_file_name = getvariable('f');

SELECT
  count(*) AS so_lan,                                        -- nhóm này lặp bao nhiêu lần
  array_agg(source_row_number ORDER BY source_row_number) AS cac_dong_trong_file,  -- số thứ tự các dòng trùng trong file
  vendor_id, tpep_pickup_datetime, tpep_dropoff_datetime, passenger_count,
  trip_distance, ratecode_id, store_and_fwd_flag, pu_location_id, do_location_id,
  payment_type, fare_amount, extra, mta_tax, tip_amount, tolls_amount,
  improvement_surcharge, total_amount, congestion_surcharge, airport_fee,
  cbd_congestion_fee
FROM raw.yellow_tripdata
WHERE source_file_name = getvariable('f')
GROUP BY vendor_id, tpep_pickup_datetime, tpep_dropoff_datetime, passenger_count,
         trip_distance, ratecode_id, store_and_fwd_flag, pu_location_id, do_location_id,
         payment_type, fare_amount, extra, mta_tax, tip_amount, tolls_amount,
         improvement_surcharge, total_amount, congestion_surcharge, airport_fee,
         cbd_congestion_fee
HAVING count(*) > 1
ORDER BY count(*) DESC;
