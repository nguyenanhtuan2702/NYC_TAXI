-- B1 (#7): valid_speed_distance / valid_speed_hours phải lấy trên đúng tập chuyến của valid_speed_trips.
-- Mỗi chuyến trong tập có vận tốc trong (0, 100] mph nên vận tốc tổng thể của mọi nhóm cũng phải
-- nằm trong khoảng đó; nhóm không có chuyến hợp lệ thì hai tổng bằng 0.
-- Test PASS khi truy vấn không trả về dòng nào.
select *
from {{ ref('mart_trip_profile') }}
where (valid_speed_trips > 0
       and (valid_speed_hours <= 0
            or valid_speed_distance <= 0
            or valid_speed_distance / valid_speed_hours > 100.001))
   or (valid_speed_trips = 0
       and (valid_speed_hours <> 0 or valid_speed_distance <> 0))
