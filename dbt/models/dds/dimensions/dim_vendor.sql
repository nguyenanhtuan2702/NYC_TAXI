-- DimVendor: mã xuất hiện trong dữ liệu chuyến đi. VendorSK = VendorID (ổn định).
-- Nhãn theo từ điển dữ liệu TLC (bản 2025): 1 Creative Mobile Technologies, 2 Curb Mobility
-- (trước đây VeriFone), 6 Myle Technologies, 7 Helix.
-- #30 tách các trường hợp trước đây chung nhãn Unknown:
--   -1 Unknown       : khóa mồ côi (Fact không tra được), phải luôn 0 dòng trong Fact;
--   -2 Missing code  : vendor_id NULL trong nguồn;
--   mã lạ không âm (ngoài 1, 2, 6, 7) giữ SK riêng, nhãn Unmapped code;
--   -3 Unmapped code : mã nguồn ÂM (vd -1, -2): không dùng SK = mã vì trùng các dòng đặc biệt;
--   Fact chỉ nối mã nguồn với dòng có SK >= 0, nên mã nguồn -1/-2 không bao giờ khớp nhầm vào
--   Unknown/Missing code.
{{ config(alias='dimvendor') }}

with codes as (
    select distinct vendor_id
    from {{ ref('stg_yellow_taxi_trips') }}
    where vendor_id >= 0
),

-- Mã trong từ điển luôn có dòng, kể cả khi tháng đang nạp chưa có chuyến nào của hãng đó.
dictionary(vendor_id) as (
    values (1), (2), (6), (7)
)

select
    -1                        as vendorsk,
    -1                        as vendorid,
    'Unknown'::varchar(50)    as vendorname

union all

select -2, -2, 'Missing code'::varchar(50)

union all

select -3, -3, 'Unmapped code'::varchar(50)

union all

select
    vendor_id,
    vendor_id,
    (case vendor_id
        when 1 then 'Creative Mobile Technologies'
        when 2 then 'Curb Mobility'
        when 6 then 'Myle Technologies'
        when 7 then 'Helix'
        else 'Unmapped code'
    end)::varchar(50)
from (select vendor_id from codes union select vendor_id from dictionary) c
