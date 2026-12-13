-- Ngưỡng vận tốc (Rule DQ09) khớp giữa hai tầng (#28, #29): số chuyến có vận tốc hợp lệ ở OLAP mart
-- (valid_speed_trips, macro olap_valid_speed trên Fact) phải bằng số chuyến trong staging thuộc
-- Fact, có quãng đường và thời lượng dương, KHÔNG bật cờ is_speed_over_100mph.
-- Trước khi sửa, hai tầng lệch 48 chuyến: staging dùng thời lượng chưa làm tròn, Fact lưu thời
-- lượng làm tròn 2 chữ số.
-- Test PASS khi truy vấn không trả về dòng nào.
with stg as (
    select count(*) as n
    from {{ ref('stg_yellow_taxi_trips') }}
    where is_valid_for_fact
      and trip_distance > 0
      and round(trip_duration_minutes, 2) > 0
      and not is_speed_over_100mph
),

mart as (
    select sum(valid_speed_trips) as n
    from {{ ref('mart_monthly_kpi') }}
)

select stg.n as staging_valid_speed_trips, mart.n as mart_valid_speed_trips
from stg cross join mart
where stg.n is distinct from mart.n
