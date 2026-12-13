-- FactTaxiTrip: mỗi dòng là một chuyến đi hợp lệ (stg.is_valid_for_fact).
-- Incremental delete+insert theo file nguồn: lượt chạy sau chỉ lấy batch mới hơn batch lớn nhất
-- đã có trong Fact; nếu một file được nạp lại (batch mới), toàn bộ dòng cũ của file đó bị xóa rồi
-- chèn lại, nên Fact không bị trùng.
-- #4: delete+insert chỉ xóa được file CÓ dòng trong lô mới. File nạp lại mà 0 dòng hợp lệ (hoặc file
-- bị xóa khỏi raw) sẽ không có dòng nào trong lô mới nên dòng cũ còn sót. pre_hook vì vậy xóa mọi
-- dòng Fact có cặp (file, batch) không còn trong raw: raw giữ đúng một batch cho mỗi file (loader
-- DELETE + INSERT theo file), nên batch cũ của file nạp lại và file đã xóa đều bị dọn, kể cả tập rỗng.
-- Cặp (file, batch) của raw chỉ ~24 dòng; so với raw (~0,5 s) thay vì staging is_valid_for_fact
-- (~49 s cho DELETE ... NOT IN trên view).
-- Sau pre_hook, MAX(batchid) của Fact có thể giảm; lô mới khi đó lấy lại cả vài file đã có, và
-- delete+insert thay chúng bằng chính các dòng đó (đúng, chỉ tốn thêm thời gian).
-- Đổi Rule (seed dq_rules) không đổi batch nên không tự cập nhật Fact: chạy
-- `dbt build --full-refresh -s fact_taxi_trips+` sau khi đổi Rule.
{{
    config(
        materialized='incremental',
        incremental_strategy='delete+insert',
        unique_key='sourcefilename',
        schema='dds',
        alias='facttaxitrip',
        pre_hook="{% if is_incremental() %}
            delete from {{ this }} f where not exists (
                select 1
                from (select distinct source_file_name, batch_id
                      from {{ source('raw', 'yellow_tripdata') }}) r
                where r.source_file_name = f.sourcefilename and r.batch_id = f.batchid)
            {% endif %}"
    )
}}

-- Nhóm cự ly tra theo khoảng nửa mở [mốc dưới, mốc dưới của nhóm kế tiếp) trên số double.
-- #37: mốc dưới không thuộc nhóm (LONG: > 5) được đẩy lên nextafter(5) = số double nhỏ nhất > 5, nên
-- 5,00 thuộc MEDIUM, 5,00005 thuộc LONG, không còn khe 5,0000 -> 5,0001 như khi mốc là 5,0001.
-- Mốc trên của nhóm cuối là +infinity (mọi giá trị > 5 đều vào LONG) thay cho NULL: điều kiện `OR upper_bound IS NULL` làm DuckDB
-- không đẩy được bộ lọc incremental xuống trước join (bước Fact từ ~1 s lên ~50 s).
WITH distance_lower AS (
    SELECT
        distancegroupsk,
        CASE WHEN mininclusive THEN mindistance::DOUBLE
             ELSE nextafter(mindistance::DOUBLE, 'infinity'::DOUBLE) END AS lower_bound
    FROM {{ ref('dim_distance_group') }}
    WHERE distancegroupsk > 0
),

distance_bounds AS (
    SELECT
        distancegroupsk,
        lower_bound,
        COALESCE(LEAD(lower_bound) OVER (ORDER BY lower_bound), 'infinity'::DOUBLE) AS upper_bound
    FROM distance_lower
),

location_ids AS (
    SELECT DISTINCT locationid
    FROM {{ ref('dim_location') }}
    WHERE locationid > 0
)

SELECT
    COALESCE(d_pu.datesk, -1)                  AS pickupdatesk,
    COALESCE(d_do.datesk, -1)                  AS dropoffdatesk,
    COALESCE(t_pu.timesk, -1)                  AS pickuptimesk,
    COALESCE(t_do.timesk, -1)                  AS dropofftimesk,
    -- #30: mã NULL -> -2 (Missing code); mã khu vực không có trong lookup và mã nguồn âm -> -3
    -- (Unmapped code); -1 (Unknown) chỉ còn cho khóa mồ côi thật, QA FACT-KEY-01 đòi 0 dòng.
    -- Mã lạ không âm của vendor/payment/rate code có dòng riêng (nhãn Unmapped code) trong Dimension.
    -- Các phép nối chỉ khớp dòng Dimension có SK/mã >= 0: mã nguồn -1, -2 không khớp nhầm dòng đặc biệt.
    CASE WHEN stg.pu_location_id IS NULL THEN -2
         WHEN l_pu.locationsk IS NOT NULL THEN l_pu.locationsk
         WHEN k_pu.locationid IS NULL THEN -3
         ELSE -1 END                           AS pickuplocationsk,
    CASE WHEN stg.do_location_id IS NULL THEN -2
         WHEN l_do.locationsk IS NOT NULL THEN l_do.locationsk
         WHEN k_do.locationid IS NULL THEN -3
         ELSE -1 END                           AS dropofflocationsk,
    CASE WHEN stg.vendor_id IS NULL THEN -2 WHEN stg.vendor_id < 0 THEN -3
         ELSE COALESCE(v.vendorsk, -1) END
                                               AS vendorsk,
    CASE WHEN stg.payment_type IS NULL THEN -2 WHEN stg.payment_type < 0 THEN -3
         ELSE COALESCE(p.paymenttypesk, -1) END
                                               AS paymenttypesk,
    CASE WHEN stg.ratecode_id IS NULL THEN -2 WHEN stg.ratecode_id < 0 THEN -3
         ELSE COALESCE(r.ratecodesk, -1) END
                                               AS ratecodesk,
    COALESCE(pg.passengergroupsk, -1)          AS passengergroupsk,
    COALESCE(dg.distancegroupsk, -1)           AS distancegroupsk,

    stg.tpep_pickup_datetime                   AS pickupdatetime,
    stg.tpep_dropoff_datetime                  AS dropoffdatetime,

    1                                          AS totaltrips,
    -- #27: NULL và số khách âm (không dùng được, cờ is_passenger_missing) ghi 0, nhóm NONE.
    CASE WHEN stg.passenger_count > 0 THEN stg.passenger_count ELSE 0 END AS passengercount,
    stg.trip_distance                          AS tripdistance,
    ROUND(stg.trip_duration_minutes, 2)        AS tripdurationminutes,
    stg.fare_amount                            AS fareamount,
    COALESCE(stg.extra, 0)                     AS extra,
    COALESCE(stg.mta_tax, 0)                   AS mtatax,
    COALESCE(stg.tip_amount, 0)                AS tipamount,
    COALESCE(stg.tolls_amount, 0)              AS tollsamount,
    COALESCE(stg.improvement_surcharge, 0)     AS improvementsurcharge,
    COALESCE(stg.congestion_surcharge, 0)      AS congestionsurcharge,
    COALESCE(stg.airport_fee, 0)               AS airportfee,
    COALESCE(stg.cbd_congestion_fee, 0)        AS cbdcongestionfee,
    stg.total_amount                           AS totalamount,

    stg.source_file_name                       AS sourcefilename,
    stg.source_row_number                      AS sourcerownumber,
    stg.batch_id                               AS batchid,
    CURRENT_TIMESTAMP                          AS loadedat

FROM {{ ref('stg_yellow_taxi_trips') }} stg

LEFT JOIN {{ ref('dim_date') }} d_pu 
    ON d_pu.fulldate = stg.tpep_pickup_datetime::date
LEFT JOIN {{ ref('dim_date') }} d_do 
    ON d_do.fulldate = stg.tpep_dropoff_datetime::date

LEFT JOIN {{ ref('dim_time') }} t_pu 
    ON t_pu.hour = EXTRACT(HOUR FROM stg.tpep_pickup_datetime)::int 
   AND t_pu.minute = EXTRACT(MINUTE FROM stg.tpep_pickup_datetime)::int
LEFT JOIN {{ ref('dim_time') }} t_do 
    ON t_do.hour = EXTRACT(HOUR FROM stg.tpep_dropoff_datetime)::int 
   AND t_do.minute = EXTRACT(MINUTE FROM stg.tpep_dropoff_datetime)::int

-- DimLocation là SCD Type 2: chọn phiên bản có hiệu lực tại thời điểm đón (trả).
-- Dòng Fact đã nạp giữ nguyên SK phiên bản cũ khi khu vực đổi; chuyến nạp sau dùng phiên bản mới.
LEFT JOIN {{ ref('dim_location') }} l_pu 
    ON l_pu.locationid = stg.pu_location_id
   AND l_pu.locationid > 0
   AND stg.tpep_pickup_datetime >= l_pu.validfrom
   AND stg.tpep_pickup_datetime <  l_pu.validto
LEFT JOIN {{ ref('dim_location') }} l_do 
    ON l_do.locationid = stg.do_location_id
   AND l_do.locationid > 0
   AND stg.tpep_dropoff_datetime >= l_do.validfrom
   AND stg.tpep_dropoff_datetime <  l_do.validto

-- #30: mã khu vực có trong lookup không (bất kể phiên bản) để tách -3 Unmapped code khỏi -1.
-- Dùng LEFT JOIN với danh sách mã (~265 dòng) thay vì NOT EXISTS tương quan: NOT EXISTS làm full
-- refresh Fact từ ~2 phút lên hơn 15 phút.
LEFT JOIN location_ids k_pu
    ON k_pu.locationid = stg.pu_location_id
LEFT JOIN location_ids k_do
    ON k_do.locationid = stg.do_location_id

LEFT JOIN {{ ref('dim_vendor') }} v 
    ON v.vendorid = stg.vendor_id
   AND v.vendorsk >= 0

LEFT JOIN {{ ref('dim_payment_type') }} p 
    ON p.paymenttypeid = stg.payment_type
   AND p.paymenttypesk >= 0

LEFT JOIN {{ ref('dim_rate_code') }} r 
    ON r.ratecodeid = stg.ratecode_id
   AND r.ratecodesk >= 0

LEFT JOIN {{ ref('dim_passenger_group') }} pg 
    ON (CASE WHEN stg.passenger_count > 0 THEN stg.passenger_count ELSE 0 END)
       BETWEEN pg.minpassengers AND pg.maxpassengers

LEFT JOIN distance_bounds dg
    ON stg.trip_distance >= dg.lower_bound
   AND stg.trip_distance < dg.upper_bound

-- Điều kiện giữ dòng định nghĩa một chỗ trong staging (stg_yellow_taxi_trips.is_valid_for_fact).
WHERE stg.is_valid_for_fact
{% if is_incremental() %}
  AND stg.batch_id > (SELECT COALESCE(MAX(batchid), 0) FROM {{ this }})
{% endif %}
