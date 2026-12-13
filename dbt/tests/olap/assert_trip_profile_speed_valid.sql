-- B1 (#7): valid_speed_distance / valid_speed_hours phải lấy trên đúng tập chuyến của valid_speed_trips.
-- Mỗi chuyến trong tập có vận tốc trong (0, ngưỡng DQ09] (mặc định 100 mph) nên vận tốc tổng thể của
-- mọi nhóm cũng phải nằm trong khoảng đó; nhóm không có chuyến hợp lệ thì hai tổng bằng 0.
-- Ngưỡng đọc từ seed dq_rules (#28, #29), không viết cố định, để test vẫn đúng khi đổi ngưỡng.
-- Test PASS khi truy vấn không trả về dòng nào.
select *
from {{ ref('mart_trip_profile') }}
where (valid_speed_trips > 0
       and (valid_speed_hours <= 0
            or valid_speed_distance <= 0
            or valid_speed_distance / valid_speed_hours > {{ dq_threshold('DQ09') }} + 0.001))
   or (valid_speed_trips = 0
       and (valid_speed_hours <> 0 or valid_speed_distance <> 0))
