-- Staging Yellow Taxi: giữ đủ mọi dòng của raw (không lọc), chuẩn hóa nhẹ,
-- thêm cột dẫn xuất và cờ chất lượng dữ liệu. Việc loại dòng do tầng DDS quyết định
-- (xem is_valid_for_fact). Quy tắc các cờ lấy từ truy vấn profiling trong sql/profiling/.
-- Mỗi cờ là một Rule trong seed dq_rules (DQ01-DQ16); cờ có ngưỡng (DQ06, DQ09, DQ12) đọc ngưỡng
-- từ seed bằng macro dq_threshold, không viết cố định trong SQL. Kỳ phân tích đọc từ seed
-- analysis_period (#32) bằng macro analysis_period_start/end.
-- NULL (#19): cờ là true/false, không bao giờ NULL. Giá trị bắt buộc bị NULL được bắt riêng bởi
-- is_required_value_missing (DQ15), nên mọi dòng bị loại khỏi Fact đều có ít nhất một cờ
-- EXCLUDE_FROM_FACT giải thích lý do (is_valid_for_fact suy ra từ chính các cờ đó, xem cuối file).
with src as (
    select * from {{ source('raw', 'yellow_tripdata') }}
),

typed as (
    select
        vendor_id,
        tpep_pickup_datetime,
        tpep_dropoff_datetime,
        passenger_count,
        trip_distance,
        ratecode_id,
        upper(trim(store_and_fwd_flag))                     as store_and_fwd_flag,
        pu_location_id,
        do_location_id,
        payment_type,
        fare_amount,
        extra,
        mta_tax,
        tip_amount,
        tolls_amount,
        improvement_surcharge,
        total_amount,
        congestion_surcharge,
        airport_fee,
        cbd_congestion_fee,

        -- cột kiểm toán
        source_file_name,
        source_row_number,
        batch_id,
        load_datetime,

        -- cột dẫn xuất
        strptime(regexp_extract(source_file_name, '(\d{4}-\d{2})', 1), '%Y-%m')::date
                                                            as source_month,
        date_diff('second', tpep_pickup_datetime, tpep_dropoff_datetime) / 60.0
                                                            as trip_duration_minutes,
        fare_amount + extra + mta_tax + tip_amount + tolls_amount + improvement_surcharge
            + coalesce(congestion_surcharge, 0) + coalesce(airport_fee, 0)
            + coalesce(cbd_congestion_fee, 0)               as component_total_amount
    from src
),

flagged as (
select
    *,
    -- Cờ chất lượng. coalesce(..., false): cờ luôn là true/false, không NULL.
    -- DQ01: mã ngoài từ điển TLC 2025 (1, 2, 6, 7; #30) hoặc NULL.
    coalesce(vendor_id is null or vendor_id not in (1, 2, 6, 7), false)
                                                            as is_vendor_unknown,
    coalesce(tpep_pickup_datetime < {{ analysis_period_start() }}
             or tpep_pickup_datetime >= {{ analysis_period_end() }}, false)
                                                            as is_pickup_out_of_period,
    coalesce(date_trunc('month', tpep_pickup_datetime)::date <> source_month, false)
                                                            as is_pickup_outside_source_month,
    coalesce(tpep_dropoff_datetime < tpep_pickup_datetime, false)
                                                            as is_dropoff_before_pickup,
    coalesce(tpep_dropoff_datetime = tpep_pickup_datetime, false)
                                                            as is_zero_duration,
    -- DQ06: tên cột giữ "24h" cho ổn định; ngưỡng thật (phút) là dq_threshold('DQ06').
    coalesce(trip_duration_minutes > {{ dq_threshold('DQ06') }}, false)
                                                            as is_duration_over_24h,
    -- DQ07 (#27): số khách âm cũng không dùng được, xử lý như thiếu (Fact ghi 0, nhóm NONE).
    coalesce(passenger_count is null or passenger_count <= 0, false)
                                                            as is_passenger_missing,
    coalesce(trip_distance <= 0, false)                     as is_distance_non_positive,
    -- DQ09: tên cột giữ "100mph" cho ổn định; ngưỡng thật là dq_threshold('DQ09').
    -- Thời lượng làm tròn 2 chữ số giống cột tripdurationminutes của Fact: mart tính vận tốc hợp lệ
    -- từ Fact (olap_valid_speed), nên hai tầng phải cùng độ chính xác. Trước đây staging dùng thời
    -- lượng chưa làm tròn và lệch mart 48 chuyến quanh mốc 100 mph (#28, #29).
    coalesce(trip_distance > 0 and round(trip_duration_minutes, 2) > 0
             and {{ trip_speed_mph('trip_distance', 'round(trip_duration_minutes, 2)') }}
                 > {{ dq_threshold('DQ09') }}, false)
                                                            as is_speed_over_100mph,
    coalesce(fare_amount < 0 or total_amount < 0, false)    as is_negative_amount,
    -- Cột phụ phí NULL (gặp ở payment_type = 0, Flex Fare): total vẫn gồm phụ phí nhưng
    -- thành phần để trống, nên không kiểm tra được tổng tiền.
    congestion_surcharge is null                            as is_surcharge_missing,
    -- Tổng tiền không khớp. Đo trên dữ liệu 2024-2025: ở nhiều dòng `extra` đã gồm sẵn
    -- phụ phí ùn tắc, CBD và/hoặc sân bay, nên chấp nhận 4 cách tính:
    --   thành phần; trừ (ùn tắc + CBD); trừ sân bay; trừ cả ba.
    -- Đây là quy luật quan sát từ dữ liệu, không phải định nghĩa chính thức của TLC.
    -- DQ12: dung sai (USD) là dq_threshold('DQ12').
    coalesce(congestion_surcharge is not null
             and abs(total_amount - component_total_amount) > {{ dq_threshold('DQ12') }}
             and abs(total_amount - (component_total_amount - congestion_surcharge
                                     - coalesce(cbd_congestion_fee, 0))) > {{ dq_threshold('DQ12') }}
             and abs(total_amount - (component_total_amount - coalesce(airport_fee, 0)))
                 > {{ dq_threshold('DQ12') }}
             and abs(total_amount - (component_total_amount - coalesce(airport_fee, 0)
                                     - congestion_surcharge
                                     - coalesce(cbd_congestion_fee, 0))) > {{ dq_threshold('DQ12') }}, false)
                                                            as is_total_mismatch,
    -- DQ13: 264 'Unknown', 265 'Outside of NYC', mã ngoài danh mục 1-265 hoặc NULL.
    -- Xét PU và DO độc lập (#30): trước đây PU NULL + DO hợp lệ cho NULL OR false = NULL -> false.
    coalesce(pu_location_id not between 1 and 263, true)
        or coalesce(do_location_id not between 1 and 263, true) as is_location_unknown,
    coalesce(payment_type = 0, false)                       as is_flex_fare,
    -- DQ15 (#19): thiếu giá trị bắt buộc. Trước đây các dòng này bị is_valid_for_fact loại (so sánh
    -- với NULL cho NULL -> false) nhưng không cờ nào bật, nên không biết vì sao chúng mất.
    (tpep_pickup_datetime is null or tpep_dropoff_datetime is null
     or fare_amount is null or total_amount is null or trip_distance is null)
                                                            as is_required_value_missing,
    -- DQ16 (#19): quãng đường âm. Trước đây chỉ nằm trong is_valid_for_fact, không có cờ riêng.
    coalesce(trip_distance < 0, false)                      as is_distance_negative
from typed
),

final as (
select
    *,
    -- Điều kiện giữ dòng trong Fact = không vi phạm Rule nào loại EXCLUDE_FROM_FACT
    -- (DQ02, DQ04, DQ05, DQ10, DQ15, DQ16). Tương đương điều kiện cũ: trả sau đón, đón trong kỳ,
    -- fare, total, quãng đường không âm, không giá trị bắt buộc nào NULL. Test
    -- assert_fact_exclusion_matches_rules kiểm danh sách này khớp rule_type trong seed dq_rules.
    not (is_pickup_out_of_period or is_dropoff_before_pickup or is_zero_duration
         or is_negative_amount or is_required_value_missing or is_distance_negative)
                                                            as is_valid_for_fact
from flagged
)

select * from final
