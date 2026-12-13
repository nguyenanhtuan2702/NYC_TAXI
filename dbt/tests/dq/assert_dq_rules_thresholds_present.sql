-- Các Rule có ngưỡng được SQL dùng qua dq_threshold() phải có trong seed dq_rules và có threshold_value.
-- Thiếu thì dq_threshold() trả NULL, cờ staging thành false và mart bỏ hết chuyến khỏi vận tốc hợp lệ
-- mà không báo lỗi gì.
-- Test PASS khi truy vấn không trả về dòng nào.
with required(rule_id) as (
    values ('DQ06'), ('DQ09'), ('DQ12')
)

select q.rule_id, 'thiếu Rule hoặc thiếu threshold_value' as loi
from required q
left join {{ ref('dq_rules') }} r on r.rule_id = q.rule_id
where r.threshold_value is null

union all

select rule_id, 'ngưỡng phải dương'
from {{ ref('dq_rules') }}
where threshold_value is not null and threshold_value <= 0
