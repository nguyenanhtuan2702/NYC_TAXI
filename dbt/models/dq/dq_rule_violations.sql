-- Thống kê vi phạm theo Rule (#3): một dòng cho mỗi Rule × tháng của file nguồn.
-- Cờ lấy tự động từ các cột is_* của stg_yellow_taxi_trips (trừ is_valid_for_fact) rồi nối với
-- seed dq_rules theo flag_column bằng FULL JOIN: cờ chưa có Rule (rule_id NULL) hoặc Rule không có
-- cờ (source_month NULL) đều hiện ra và bị test assert_dq_rules_match_flags chặn.
-- Một lần quét staging (đếm có điều kiện), sau đó xoay dọc trên bảng đếm nhỏ (24 dòng).
{{ config(materialized='table', schema='dq') }}

{%- set flags = [] -%}
{%- if execute -%}
    {%- for col in adapter.get_columns_in_relation(ref('stg_yellow_taxi_trips')) -%}
        {%- if col.name.startswith('is_') and col.name != 'is_valid_for_fact' -%}
            {%- do flags.append(col.name) -%}
        {%- endif -%}
    {%- endfor -%}
    {%- if flags | length == 0 -%}
        {{ exceptions.raise_compiler_error("Không tìm thấy cờ is_* trong stg_yellow_taxi_trips: build staging trước.") }}
    {%- endif -%}
{%- endif %}

with counts as (
    select
        source_month,
        count(*)                                                as total_rows,
        count(*) filter (where is_valid_for_fact)               as fact_rows
        {%- for f in flags %},
        count(*) filter (where {{ f }})                         as {{ f }}__all,
        count(*) filter (where {{ f }} and is_valid_for_fact)   as {{ f }}__fact
        {%- endfor %}
    from {{ ref('stg_yellow_taxi_trips') }}
    group by source_month
),

long as (
    {%- for f in flags %}
    select source_month, '{{ f }}' as flag_column, total_rows, fact_rows,
           {{ f }}__all as violated_rows, {{ f }}__fact as violated_rows_in_fact
    from counts
    {%- if not loop.last %}
    union all
    {%- endif %}
    {%- endfor %}
)

select
    r.rule_id,
    r.rule_name,
    coalesce(r.flag_column, l.flag_column)                          as flag_column,
    r.rule_type,
    r.threshold_value,
    r.threshold_unit,
    l.source_month,
    l.total_rows,
    l.violated_rows,
    round(100.0 * l.violated_rows / nullif(l.total_rows, 0), 4)    as violated_pct,
    -- Dòng vi phạm vẫn nằm trong Fact (Rule FLAG_ONLY / EXCLUDE_FROM_AVG) và dòng không vào Fact.
    l.violated_rows_in_fact,
    l.violated_rows - l.violated_rows_in_fact                      as violated_rows_not_in_fact,
    l.fact_rows,
    current_timestamp                                               as built_at
from long l
full join {{ ref('dq_rules') }} r on r.flag_column = l.flag_column
