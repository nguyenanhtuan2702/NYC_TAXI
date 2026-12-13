-- Mỗi cờ is_* của staging có đúng một Rule trong seed dq_rules và ngược lại (#1, #3).
-- dq_rule_violations nối cờ với Rule bằng FULL JOIN: cờ chưa khai báo Rule có rule_id NULL,
-- Rule khai báo sai tên cờ có source_month NULL.
-- Tổng total_rows của mỗi Rule phải bằng số dòng staging (không mất tháng nào).
-- Test PASS khi truy vấn không trả về dòng nào.
select flag_column, rule_id, 'cờ chưa có Rule' as loi
from {{ ref('dq_rule_violations') }}
where rule_id is null

union all

select flag_column, rule_id, 'Rule không có cờ tương ứng trong staging'
from {{ ref('dq_rule_violations') }}
where source_month is null

union all

select flag_column, rule_id, 'tổng total_rows khác số dòng staging'
from {{ ref('dq_rule_violations') }}
where rule_id is not null and source_month is not null
group by flag_column, rule_id
having sum(total_rows) <> (select count(*) from {{ ref('stg_yellow_taxi_trips') }})
