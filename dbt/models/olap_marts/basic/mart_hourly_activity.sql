-- Lượt đón và lượt trả theo ngày × giờ × khu vực (zone) × hãng xe, hai vai trò trong cùng một bảng
-- (activity_role). Phục vụ A4 (đón/trả theo giờ, khung giờ, thứ, tháng), A2 ở mức giờ (doanh thu
-- theo quận/zone × hãng xe × ngày/giờ, #6), 5b (doanh thu quận × tháng × khung giờ).
-- Khu vực theo vai trò: pickup → khu vực đón, dropoff → khu vực trả (phiên bản SCD2 tại thời điểm
-- chuyến đi, nối theo SK). borough vẫn giữ nên các measure cũ theo quận không đổi.
-- Doanh thu (total_revenue) gắn với chuyến; khi cộng, chỉ lấy MỘT vai trò để không tính hai lần
-- (doanh thu theo zone/hãng của A2: activity_role = 'pickup').
with pickup as (
    select
        'pickup'                as activity_role,
        f.pickupdatesk          as datesk,
        f.pickuptimesk          as timesk,
        f.pickuplocationsk      as locationsk,
        f.vendorsk,
        f.totaltrips,
        f.passengercount,
        f.totalamount
    from {{ ref('fact_taxi_trips') }} f
),

dropoff as (
    select
        'dropoff',
        f.dropoffdatesk,
        f.dropofftimesk,
        f.dropofflocationsk,
        f.vendorsk,
        f.totaltrips,
        f.passengercount,
        f.totalamount
    from {{ ref('fact_taxi_trips') }} f
),

events as (
    select * from pickup
    union all
    select * from dropoff
)

select
    e.activity_role,
    e.datesk,
    d.fulldate,
    d.year,
    d.month,
    d.monthname,
    d.dayofweek,
    d.dayname,
    t.hour,
    t.timeofday,
    t.timeslot,
    e.locationsk,
    l.locationid,
    l.borough,
    l.zone,
    e.vendorsk,
    v.vendorname,
    sum(e.totaltrips)::bigint     as total_trips,
    sum(e.passengercount)::bigint as total_passengers,
    sum(e.totalamount)      as total_revenue
from events e
left join {{ ref('dim_date') }}     d on d.datesk = e.datesk
left join {{ ref('dim_time') }}     t on t.timesk = e.timesk
left join {{ ref('dim_location') }} l on l.locationsk = e.locationsk
left join {{ ref('dim_vendor') }}   v on v.vendorsk = e.vendorsk
group by all
