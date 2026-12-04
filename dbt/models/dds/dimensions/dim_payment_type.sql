-- DimPaymentType: mã xuất hiện trong dữ liệu chuyến đi. PaymentTypeSK = PaymentTypeID (ổn định).
-- Nhãn theo từ điển dữ liệu TLC (bản 2025): 0 Flex Fare, 1 Credit card, 2 Cash, 3 No charge,
-- 4 Dispute, 5 Unknown (chính nguồn ghi "không rõ"), 6 Voided trip.
-- #30 tách các trường hợp trước đây chung nhãn Unknown:
--   -1 Unknown       : khóa mồ côi (Fact không tra được), phải luôn 0 dòng trong Fact;
--   -2 Missing code  : payment_type NULL trong nguồn;
--   0 Flex Fare      : trước đây gộp vào Unknown;
--   mã lạ không âm (ngoài 0-6) giữ SK riêng, nhãn Unmapped code;
--   -3 Unmapped code : mã nguồn ÂM (vd -1, -2): không dùng SK = mã vì trùng các dòng đặc biệt;
--   Fact chỉ nối mã nguồn với dòng có SK >= 0, nên mã nguồn -1/-2 không bao giờ khớp nhầm vào
--   Unknown/Missing code.
{{ config(alias='dimpaymenttype') }}

with codes as (
    select distinct payment_type::int as payment_type
    from {{ ref('stg_yellow_taxi_trips') }}
    where payment_type >= 0
)

select
    -1                        as paymenttypesk,
    -1                        as paymenttypeid,
    'Unknown'::varchar(50)    as paymenttypename

union all

select -2, -2, 'Missing code'::varchar(50)

union all

select -3, -3, 'Unmapped code'::varchar(50)

union all

select
    payment_type,
    payment_type,
    (case payment_type
        when 0 then 'Flex Fare'
        when 1 then 'Credit card'
        when 2 then 'Cash'
        when 3 then 'No charge'
        when 4 then 'Dispute'
        when 5 then 'Unknown'
        when 6 then 'Voided trip'
        else 'Unmapped code'
    end)::varchar(50)
from codes
