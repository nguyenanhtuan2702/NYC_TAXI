-- DimLocation: SCD Type 2 từ snapshot Taxi Zone Lookup (snap_taxi_zone_lookup).
-- Mỗi phiên bản của một LocationID là một dòng, có khoảng hiệu lực [ValidFrom, ValidTo).
-- LocationSK = LocationID * 100 + VersionNo (vd 132 phiên bản 1 -> 13201): số nguyên, ổn định
-- giữa các lần build, đọc được LocationID từ SK. Giới hạn: tối đa 99 phiên bản mỗi LocationID
-- (test assert_dim_location_scd2_valid chặn từ phiên bản 100: 132*100+100 = 13300 lấn sang dải của
-- zone 133; phiên bản 101 = 13301 trùng thật với zone 133 phiên bản 1).
-- Chính sách SCD2 (#37):
--   - Hiệu lực: phiên bản mới có hiệu lực từ thời điểm chạy snapshot (ngày quan sát), vì nguồn TLC không
--     có ngày hiệu lực. Chuyến đã đón trước thời điểm đó giữ phiên bản cũ.
--   - Xóa ở nguồn: snapshot dùng hard_deletes: ignore, nên LocationID bị xóa khỏi lookup vẫn giữ phiên
--     bản hiện hành (chuyến cũ vẫn tra được khu vực); không tạo phiên bản "đã xóa".
-- Phiên bản đầu tiên có ValidFrom = 1900-01-01: snapshot chỉ biết thời điểm chạy (không biết
-- khu vực có từ khi nào), nên coi phiên bản đầu tiên áp dụng cho mọi chuyến trước đó.
-- Fact tra khóa theo LocationID và thời điểm đón/trả nằm trong khoảng hiệu lực.
-- #30 tách các trường hợp trước đây chung nhãn Unknown:
--   -1 Unknown       : khóa mồ côi (Fact không tra được phiên bản), phải luôn 0 dòng trong Fact;
--   -2 Missing code  : mã khu vực NULL trong nguồn;
--   -3 Unmapped code : mã khu vực không có trong Taxi Zone Lookup;
--   IsOnMap = false  : khu vực không có hình trên bản đồ (264 Unknown, 265 Outside of NYC, và các
--                      dòng đặc biệt ở trên); chỉ 1-263 có trong shapefile Taxi Zones.
{{ config(alias='dimlocation') }}

with versions as (
    select
        location_id,
        borough,
        zone,
        service_zone,
        dbt_valid_from::timestamp                                   as dbt_valid_from,
        dbt_valid_to::timestamp                                     as dbt_valid_to,
        row_number() over (partition by location_id order by dbt_valid_from) as version_no
    from {{ ref('snap_taxi_zone_lookup') }}
    where location_id is not null
)

select
    -1                                  as locationsk,
    -1                                  as locationid,
    'Unknown'::varchar(50)              as borough,
    'Unknown'::varchar(100)             as zone,
    'Unknown'::varchar(50)              as servicezone,
    1                                   as versionno,
    timestamp '1900-01-01'              as validfrom,
    timestamp '9999-12-31'              as validto,
    true                                as iscurrent,
    false                               as isonmap

union all

select -2, -2, 'Missing code', 'Missing code', 'Missing code', 1,
       timestamp '1900-01-01', timestamp '9999-12-31', true, false

union all

select -3, -3, 'Unmapped code', 'Unmapped code', 'Unmapped code', 1,
       timestamp '1900-01-01', timestamp '9999-12-31', true, false

union all

select
    location_id * 100 + version_no,
    location_id,
    borough::varchar(50),
    zone::varchar(100),
    service_zone::varchar(50),
    version_no,
    case when version_no = 1 then timestamp '1900-01-01' else dbt_valid_from end,
    coalesce(dbt_valid_to, timestamp '9999-12-31'),
    dbt_valid_to is null,
    location_id between 1 and 263
from versions
