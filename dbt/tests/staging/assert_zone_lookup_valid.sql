-- #26: Taxi Zone Lookup ở staging phải dùng được cho DimLocation:
--   - location_id không NULL, không trùng;
--   - borough, zone không rỗng sau khi trim (chuỗi chỉ có khoảng trắng vẫn qua được not_null);
--   - có ít nhất một dòng.
-- Loader (export_zone_lookup.py) đã chặn các lỗi này trước khi ghi raw; test này là lớp chặn thứ hai.
-- Test PASS khi truy vấn không trả về dòng nào.
select location_id, 'location_id NULL' as loi
from {{ ref('stg_taxi_zone_lookup') }}
where location_id is null

union all
select location_id, 'location_id trùng'
from {{ ref('stg_taxi_zone_lookup') }}
where location_id is not null
group by location_id
having count(*) > 1

union all
select location_id, 'borough hoặc zone rỗng'
from {{ ref('stg_taxi_zone_lookup') }}
where coalesce(borough, '') = '' or coalesce(zone, '') = ''

union all
select null, 'lookup không có dòng nào'
from {{ ref('stg_taxi_zone_lookup') }}
having count(*) = 0
