{#
  Rule chất lượng dữ liệu (#1, #2, #28, #29).

  dq_threshold(rule_id): ngưỡng của Rule, đọc từ seed dq_rules LÚC CHẠY (truy vấn con vô hướng,
  DuckDB tính một lần cho cả câu lệnh). Đổi ngưỡng: sửa dbt/seeds/dq_rules.csv rồi dbt build.
  Rule thiếu ngưỡng thì truy vấn con trả NULL, mọi so sánh thành NULL: test
  assert_dq_rules_thresholds_present chặn trường hợp này.

  trip_speed_mph(distance, duration_minutes): vận tốc (dặm/giờ). Staging và OLAP mart dùng chung
  macro này và chung ngưỡng DQ09, nên cờ is_speed_over_100mph và vận tốc hợp lệ của mart khớp nhau.
#}
{% macro dq_threshold(rule_id) -%}
    (select threshold_value from {{ ref('dq_rules') }} where rule_id = '{{ rule_id }}')
{%- endmacro %}

{% macro trip_speed_mph(distance, duration_minutes) -%}
    {{ distance }} / ({{ duration_minutes }} / 60.0)
{%- endmacro %}
