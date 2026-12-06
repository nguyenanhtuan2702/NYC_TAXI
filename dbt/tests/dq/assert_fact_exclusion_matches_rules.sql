-- Điều kiện giữ dòng trong Fact (#19): is_valid_for_fact ở staging được suy ra từ đúng 6 cờ
-- (DQ02, DQ04, DQ05, DQ10, DQ15, DQ16). Danh sách cờ có rule_type = EXCLUDE_FROM_FACT trong seed
-- dq_rules phải trùng đúng danh sách này: đổi rule_type trong seed mà không sửa staging (hoặc ngược
-- lại) thì báo, vì khi đó bảng Rule mô tả sai điều Fact thật sự làm.
-- Vì is_valid_for_fact = NOT (hợp của 6 cờ), mọi dòng bị loại khỏi Fact luôn có ít nhất một cờ
-- EXCLUDE_FROM_FACT giải thích lý do (lỗi cũ: dòng NULL bị loại mà không cờ nào bật).
-- Test PASS khi truy vấn không trả về dòng nào.
with in_code(flag_column) as (
    values ('is_pickup_out_of_period'), ('is_dropoff_before_pickup'), ('is_zero_duration'),
           ('is_negative_amount'), ('is_required_value_missing'), ('is_distance_negative')
),

in_seed as (
    select flag_column from {{ ref('dq_rules') }} where rule_type = 'EXCLUDE_FROM_FACT'
)

select coalesce(c.flag_column, s.flag_column) as flag_column,
       case when s.flag_column is null then 'staging loại theo cờ này nhưng seed không ghi EXCLUDE_FROM_FACT'
            else 'seed ghi EXCLUDE_FROM_FACT nhưng staging không loại theo cờ này' end as loi
from in_code c
full join in_seed s on s.flag_column = c.flag_column
where c.flag_column is null or s.flag_column is null

