-- DimDate: mỗi ngày từ đầu kỳ phân tích tới hết tháng NGAY SAU tháng cuối của kỳ, cộng dòng
-- Unknown (-1). Kỳ đọc từ seed analysis_period (#32); với kỳ 2024-01 .. 2025-12 là
-- 2024-01-01 .. 2026-01-31. Chuyến đón trong kỳ có thể trả khách sang tháng sau (thực tế muộn nhất
-- 2026-01-05), nên kéo dài thêm một tháng để DropoffDateSK không rơi vào Unknown.
-- DateSK = YYYYMMDD: ổn định giữa các lần build, Fact incremental không bị lệch khóa.
{{ config(alias='dimdate') }}

with period as (
    select start_month, end_month from {{ ref('analysis_period') }}
),

days as (
    select unnest(generate_series(start_month::timestamp,
                                  (end_month + interval 2 month - interval 1 day)::timestamp,
                                  interval 1 day))::date as full_date
    from period
)

select
    -1                        as datesk,
    '1900-01-01'::date        as fulldate,
    -1                        as day,
    -1                        as dayofweek,
    'Unknown'::varchar(20)    as dayname,
    -1                        as weekofyear,
    -1                        as month,
    'Unknown'::varchar(20)    as monthname,
    -1                        as quarter,
    -1                        as year

union all

select
    strftime(full_date, '%Y%m%d')::int,
    full_date,
    extract(day from full_date)::int,
    extract(isodow from full_date)::int,
    strftime(full_date, '%A')::varchar(20),
    extract(week from full_date)::int,
    extract(month from full_date)::int,
    strftime(full_date, '%B')::varchar(20),
    extract(quarter from full_date)::int,
    extract(year from full_date)::int
from days
