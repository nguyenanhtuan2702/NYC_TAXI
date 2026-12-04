-- Hồ sơ chuyến đi theo tháng: quận đón × nhóm hành khách × mã giá × nhóm cự ly × hình thức thanh toán.
-- Phục vụ A5 (số chuyến theo nhóm khách, mã giá, nhóm cự ly), B1 (tỷ lệ boa và vận tốc trung
-- bình theo mã giá), B3 (biến động theo mã giá, nhóm cự ly).
-- pickup_borough (#12): quận của khu vực đón, phiên bản SCD2 tại thời điểm đón (nối theo SK), để
-- slicer quận áp được vào trang Trip Profile.
select
    d.year,
    d.month,
    l.borough               as pickup_borough,
    f.passengergroupsk,
    pg.passengergroupcode,
    pg.passengergroupname,
    f.ratecodesk,
    r.ratecodename,
    f.distancegroupsk,
    dg.distancegroupcode,
    dg.distancegroupname,
    f.paymenttypesk,
    p.paymenttypename,
    {{ olap_trip_measures('f') }},
    -- B1 (#7): tổng quãng đường và tổng giờ của ĐÚNG tập chuyến có vận tốc hợp lệ (cùng điều kiện
    -- với valid_speed_trips). Vận tốc tổng thể = sum(valid_speed_distance) / sum(valid_speed_hours);
    -- tử và mẫu cùng một tập chuyến, khác total_distance / total_duration_minutes (lấy trên mọi chuyến).
    coalesce(sum(f.tripdistance) filter (where {{ olap_valid_speed('f') }}), 0)
                                                                        as valid_speed_distance,
    coalesce(sum(f.tripdurationminutes) filter (where {{ olap_valid_speed('f') }}), 0) / 60.0
                                                                        as valid_speed_hours
from {{ ref('fact_taxi_trips') }} f
left join {{ ref('dim_date') }}            d  on d.datesk = f.pickupdatesk
left join {{ ref('dim_location') }}        l  on l.locationsk = f.pickuplocationsk
left join {{ ref('dim_passenger_group') }} pg on pg.passengergroupsk = f.passengergroupsk
left join {{ ref('dim_rate_code') }}       r  on r.ratecodesk = f.ratecodesk
left join {{ ref('dim_distance_group') }}  dg on dg.distancegroupsk = f.distancegroupsk
left join {{ ref('dim_payment_type') }}    p  on p.paymenttypesk = f.paymenttypesk
group by all
