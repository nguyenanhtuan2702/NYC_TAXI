-- Mỗi Dimension phải có đúng một dòng Unknown (SK = -1) để Fact gán khóa mồ côi.
-- #30: Dimension có mã nguồn có thể NULL phải có đúng một dòng Missing code (SK = -2);
-- Các Dimension này cũng có đúng một dòng Unmapped code (SK = -3) cho mã ngoài lookup / mã nguồn âm.
-- Test PASS khi truy vấn không trả về dòng nào.
{% set dims = [
    ('dim_date', 'datesk'), ('dim_time', 'timesk'), ('dim_location', 'locationsk'),
    ('dim_vendor', 'vendorsk'), ('dim_payment_type', 'paymenttypesk'),
    ('dim_rate_code', 'ratecodesk'), ('dim_passenger_group', 'passengergroupsk'),
    ('dim_distance_group', 'distancegroupsk')
] %}

{% for model, sk in dims %}
select '{{ model }}' as dimension, count(*) as unknown_rows
from {{ ref(model) }}
where {{ sk }} = -1
having count(*) <> 1
union all
{% endfor %}

{% set special = [
    ('dim_location', 'locationsk', -2, 'borough', 'Missing code'),
    ('dim_location', 'locationsk', -3, 'borough', 'Unmapped code'),
    ('dim_vendor', 'vendorsk', -2, 'vendorname', 'Missing code'),
    ('dim_payment_type', 'paymenttypesk', -2, 'paymenttypename', 'Missing code'),
    ('dim_rate_code', 'ratecodesk', -2, 'ratecodename', 'Missing code'),
    ('dim_vendor', 'vendorsk', -3, 'vendorname', 'Unmapped code'),
    ('dim_payment_type', 'paymenttypesk', -3, 'paymenttypename', 'Unmapped code'),
    ('dim_rate_code', 'ratecodesk', -3, 'ratecodename', 'Unmapped code')
] %}

{% for model, sk, value, name_col, label in special %}
select '{{ model }} SK {{ value }}', count(*)
from {{ ref(model) }}
where {{ sk }} = {{ value }} and {{ name_col }} = '{{ label }}'
having count(*) <> 1
{% if not loop.last %}union all{% endif %}
{% endfor %}
