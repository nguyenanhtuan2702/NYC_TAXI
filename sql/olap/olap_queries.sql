-- Truy vấn OLAP của báo cáo mục 6 (cú pháp DuckDB, chỉ đọc các bảng tổng hợp do dbt dựng).
-- Mỗi khối "-- ===== <mã>" là một câu chạy độc lập; khối đuôi _PHU lấy số cho phần nhận xét.
-- Chạy cả file:
--   Get-Content -Raw -Encoding utf8 sql\olap\olap_queries.sql | docker compose exec -T mage python /home/src/sql/run_sql.py

-- ===== A1
SELECT year, month, day, SUM(total_trips) AS trips, SUM(total_passengers) AS passengers
FROM olap.mart_trips_daily
GROUP BY ROLLUP (year, month, day)
ORDER BY year, month, day;

-- ===== A2
SELECT borough,
  SUM(total_revenue) FILTER (WHERE fulldate='2025-05-15' AND hour=18 AND vendorname='Creative Mobile Technologies') AS cmt_18h,
  SUM(total_revenue) FILTER (WHERE fulldate='2025-05-15' AND hour=18 AND vendorname='Curb Mobility') AS curb_18h,
  SUM(total_revenue) FILTER (WHERE fulldate='2025-05-15' AND hour=18) AS total_18h,
  SUM(total_revenue) AS total_2025
FROM olap.mart_hourly_activity
WHERE activity_role='pickup' AND year=2025
GROUP BY borough
ORDER BY total_2025 DESC;

-- ===== A3
SELECT borough, month,
  SUM(total_trips) FILTER (WHERE paymenttypename='Credit card') AS card,
  SUM(total_trips) FILTER (WHERE paymenttypename='Cash') AS cash,
  SUM(total_trips) FILTER (WHERE paymenttypename='Flex Fare') AS flex,
  SUM(total_trips) AS total
FROM olap.mart_trips_daily
WHERE year=2025
GROUP BY borough, month
ORDER BY borough, month;

-- ===== A4
SELECT timeofday,   -- đổi thành hour, dayname hoặc month để xem mức khác
  SUM(total_trips) FILTER (WHERE activity_role='pickup') AS pickups,
  SUM(total_trips) FILTER (WHERE activity_role='dropoff') AS dropoffs
FROM olap.mart_hourly_activity
GROUP BY timeofday
ORDER BY pickups DESC;

-- ===== A4_PHU
SELECT hour, SUM(total_trips) AS pickups
FROM olap.mart_hourly_activity WHERE activity_role='pickup'
GROUP BY hour ORDER BY pickups DESC;

-- ===== A5
SELECT ratecodename, passengergroupname,
  SUM(total_trips) FILTER (WHERE distancegroupcode='SHORT') AS under_2,
  SUM(total_trips) FILTER (WHERE distancegroupcode='MEDIUM') AS from_2_to_5,
  SUM(total_trips) FILTER (WHERE distancegroupcode='LONG') AS over_5,
  SUM(total_trips) AS total
FROM olap.mart_trip_profile
GROUP BY ratecodename, passengergroupname
ORDER BY total DESC
LIMIT 5;

-- ===== A6
SELECT borough, SUM(total_trips) AS trips, SUM(total_passengers) AS passengers,
  SUM(total_revenue) AS revenue, SUM(total_revenue)/SUM(total_trips) AS per_trip
FROM olap.mart_trips_daily     -- thêm WHERE year / vendorname / paymenttypename để lọc
GROUP BY borough
ORDER BY trips DESC;   -- không LIMIT để hiện đủ mọi quận, kể cả Staten Island

-- ===== A6_PHU
SELECT zone, SUM(total_revenue) AS revenue,
  100*SUM(total_revenue)/SUM(SUM(total_revenue)) OVER () AS share
FROM olap.mart_trips_daily WHERE borough='Queens'
GROUP BY zone ORDER BY revenue DESC LIMIT 2;

-- ===== A7
SELECT pickup_locationid, pickup_zone, dropoff_locationid, dropoff_zone,
  SUM(total_trips) AS trips, SUM(total_revenue)/SUM(total_trips) AS per_trip
FROM olap.mart_routes_monthly   -- thêm WHERE year / month để lọc kỳ
GROUP BY ALL
ORDER BY trips DESC
LIMIT 5;

-- ===== A8
SELECT year, SUM(total_trips) AS trips, SUM(total_revenue) AS revenue,
  SUM(total_revenue)/SUM(total_trips) AS per_trip
FROM olap.mart_trips_daily
GROUP BY ROLLUP (year)
ORDER BY year;

-- ===== B1
SELECT ratecodename, SUM(total_trips) AS trips,
  100*SUM(credit_tip_amount)/NULLIF(SUM(credit_fare_amount),0) AS tip_rate,
  SUM(valid_speed_distance)/NULLIF(SUM(valid_speed_hours),0) AS speed_mph
FROM olap.mart_trip_profile
GROUP BY ratecodename
ORDER BY trips DESC;

-- ===== B2
SELECT year, month, total_trips, total_revenue, avg_revenue_per_trip,
  total_revenue/day(last_day(month_start)) AS per_day
FROM olap.mart_monthly_kpi
WHERE month IN (5,6)
ORDER BY year, month;

-- ===== B2_YEUTO
WITH parts AS (
  SELECT 'Biểu phí' AS dim, ratecodename AS item, month, total_revenue FROM olap.mart_trips_daily WHERE year=2025
  UNION ALL
  SELECT 'Quận đón', borough, month, total_revenue FROM olap.mart_trips_daily WHERE year=2025
)
SELECT dim, item,
  SUM(total_revenue) FILTER (WHERE month=6) - SUM(total_revenue) FILTER (WHERE month=5) AS delta
FROM parts
GROUP BY dim, item
ORDER BY ABS(delta) DESC
LIMIT 5;

-- ===== B3
SELECT month, SUM(total_trips) AS trips, SUM(total_revenue) AS revenue,
  SUM(total_revenue)/SUM(total_trips) AS per_trip,
  SUM(fare_amount)/SUM(total_trips) AS fare,
  SUM(tip_amount)/SUM(total_trips) AS tip,
  SUM(total_duration_minutes)/SUM(valid_duration_trips) AS minutes,
  SUM(valid_speed_distance)/SUM(valid_speed_trips) AS miles,
  SUM(valid_speed_distance)/SUM(valid_speed_hours) AS mph
FROM olap.mart_trip_profile
WHERE year=2024 AND month IN (11,12)
GROUP BY month
ORDER BY month;

-- ===== B4
SELECT month, total_trips, total_revenue,
  100*revenue_growth_mom AS revenue_mom,
  100*trip_growth_yoy AS trips_yoy,
  100*revenue_growth_yoy AS revenue_yoy
FROM olap.mart_monthly_kpi
WHERE year=2025
ORDER BY month;

-- ===== B4_PHU
SELECT paymenttypename,
  SUM(total_trips) FILTER (WHERE year=2024) AS trips_2024,
  SUM(total_trips) FILTER (WHERE year=2025) AS trips_2025
FROM olap.mart_trips_daily
GROUP BY paymenttypename;

-- ===== B5A
WITH ends AS (
  SELECT pickup_locationid AS id, pickup_zone AS zone, total_trips AS up, 0 AS off FROM olap.mart_routes_monthly
  UNION ALL
  SELECT dropoff_locationid, dropoff_zone, 0, total_trips FROM olap.mart_routes_monthly
)
SELECT id, zone, SUM(up) AS pickups, SUM(off) AS dropoffs
FROM ends
GROUP BY id, zone
ORDER BY pickups DESC
LIMIT 5;

-- ===== B5B_THANG
SELECT month,
  SUM(total_revenue) FILTER (WHERE borough='Manhattan')/1e6 AS manhattan,
  SUM(total_revenue) FILTER (WHERE borough='Queens')/1e6 AS queens,
  SUM(total_revenue) FILTER (WHERE borough='Brooklyn')/1e6 AS brooklyn,
  SUM(total_revenue) FILTER (WHERE borough='Bronx')/1e6 AS bronx
FROM olap.mart_hourly_activity
WHERE activity_role='pickup' AND year=2025
GROUP BY month
ORDER BY month;

-- ===== B5B_GIO
SELECT hour,
  SUM(total_revenue) FILTER (WHERE borough='Manhattan')/1e6 AS manhattan,
  SUM(total_revenue) FILTER (WHERE borough='Queens')/1e6 AS queens,
  SUM(total_revenue) FILTER (WHERE borough='Brooklyn')/1e6 AS brooklyn,
  SUM(total_revenue) FILTER (WHERE borough='Bronx')/1e6 AS bronx
FROM olap.mart_hourly_activity
WHERE activity_role='pickup'
GROUP BY hour
ORDER BY hour;

-- ===== DOICHIEU
WITH all_tables AS (
  SELECT 'FactTaxiTrip (gốc)' AS name, SUM(totaltrips) AS trips, SUM(totalamount) AS revenue FROM dds.facttaxitrip
  UNION ALL SELECT 'mart_trips_daily', SUM(total_trips), SUM(total_revenue) FROM olap.mart_trips_daily
  UNION ALL SELECT 'mart_routes_monthly', SUM(total_trips), SUM(total_revenue) FROM olap.mart_routes_monthly
  UNION ALL SELECT 'mart_trip_profile', SUM(total_trips), SUM(total_revenue) FROM olap.mart_trip_profile
  UNION ALL SELECT 'mart_monthly_kpi', SUM(total_trips), SUM(total_revenue) FROM olap.mart_monthly_kpi
  UNION ALL SELECT 'mart_hourly_activity (đón)', SUM(total_trips), SUM(total_revenue)
            FROM olap.mart_hourly_activity WHERE activity_role='pickup'
  UNION ALL SELECT 'mart_hourly_activity (trả)', SUM(total_trips), SUM(total_revenue)
            FROM olap.mart_hourly_activity WHERE activity_role='dropoff'
)
SELECT * FROM all_tables;
