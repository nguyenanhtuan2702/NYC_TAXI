-- DimRateCode: mã xuất hiện trong dữ liệu chuyến đi. RateCodeSK = RateCodeID (ổn định).
-- Nhãn theo từ điển dữ liệu TLC: 1 Standard rate, 2 JFK, 3 Newark, 4 Nassau or Westchester,
-- 5 Negotiated fare, 6 Group ride, 99 Unknown (chính nguồn ghi "Null/unknown").
-- #30 tách các trường hợp trước đây chung nhãn Unknown:
--   -1 Unknown       : khóa mồ côi (Fact không tra được), phải luôn 0 dòng trong Fact;
--   -2 Missing code  : ratecode_id NULL trong nguồn (trước đây quy về 99; gặp ở chuyến Flex Fare);
--   mã lạ không âm (ngoài 1-6, 99) giữ SK riêng, nhãn Unmapped code;
--   -3 Unmapped code : mã nguồn ÂM (vd -1, -2): không dùng SK = mã vì trùng các dòng đặc biệt;
--   Fact chỉ nối mã nguồn với dòng có SK >= 0, nên mã nguồn -1/-2 không bao giờ khớp nhầm vào
--   Unknown/Missing code.
{{ config(alias='dimratecode') }}

with codes as (
    select distinct ratecode_id::int as ratecode_id
    from {{ ref('stg_yellow_taxi_trips') }}
    where ratecode_id >= 0
)

select
    -1                        as ratecodesk,
    -1                        as ratecodeid,
    'Unknown'::varchar(50)    as ratecodename

union all

select -2, -2, 'Missing code'::varchar(50)

union all

select -3, -3, 'Unmapped code'::varchar(50)

union all

select
    ratecode_id,
    ratecode_id,
    (case ratecode_id
        when 1 then 'Standard rate'
        when 2 then 'JFK'
        when 3 then 'Newark'
        when 4 then 'Nassau or Westchester'
        when 5 then 'Negotiated fare'
        when 6 then 'Group ride'
        when 99 then 'Unknown'
        else 'Unmapped code'
    end)::varchar(50)
from codes
