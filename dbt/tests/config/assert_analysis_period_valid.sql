-- Kỳ phân tích (#32): seed analysis_period có đúng 1 dòng, tháng đầu không sau tháng cuối, cả hai là
-- ngày đầu tháng; DimDate phủ đúng từ ngày đầu kỳ tới hết tháng sau tháng cuối (không thừa, không thiếu).
-- Test PASS khi truy vấn không trả về dòng nào.
with p as (
    select * from {{ ref('analysis_period') }}
),

d as (
    select min(fulldate) as first_day, max(fulldate) as last_day, count(*) as days
    from {{ ref('dim_date') }}
    where datesk > 0
)

select 'seed analysis_period phải có đúng 1 dòng' as loi
from (select count(*) as n from p)
where n <> 1

union all

select 'start_month, end_month phải là ngày 01 và start_month <= end_month'
from p
where day(start_month) <> 1 or day(end_month) <> 1 or start_month > end_month

union all

select 'DimDate không phủ đúng kỳ: ' || d.first_day || ' .. ' || d.last_day || ' (' || d.days || ' ngày)'
from p cross join d
where d.first_day <> p.start_month
   or d.last_day <> (p.end_month + interval 2 month - interval 1 day)::date
   or d.days <> date_diff('day', p.start_month, (p.end_month + interval 2 month)::date)
