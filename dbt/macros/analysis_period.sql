{#
  Kỳ phân tích (#32), đọc từ seed analysis_period LÚC CHẠY (truy vấn con vô hướng, DuckDB tính một
  lần cho cả câu lệnh), giống cách dq_threshold đọc ngưỡng Rule.

  analysis_period_start(): ngày đầu của tháng đầu (được tính).
  analysis_period_end()  : ngày đầu của tháng NGAY SAU tháng cuối (không tính), để so sánh nửa mở
                           pickup >= start and pickup < end.
  Đổi kỳ: sửa dbt/seeds/analysis_period.csv rồi `dbt build --full-refresh`.
#}
{% macro analysis_period_start() -%}
    (select start_month::timestamp from {{ ref('analysis_period') }})
{%- endmacro %}

{% macro analysis_period_end() -%}
    (select (end_month + interval 1 month)::timestamp from {{ ref('analysis_period') }})
{%- endmacro %}
