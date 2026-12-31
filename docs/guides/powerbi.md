# Power BI: dựng báo cáo từ OLAP mart

Luồng dữ liệu:

```text
DuckDB (olap.*, dds.dim*) ──export-bi──> data/bi/*.parquet ──Power Query──> Power BI model ──> báo cáo
                                         powerbi/map_shapes/ (TopoJSON, tâm khu vực)
```

Power BI không đọc trực tiếp file DuckDB (cần cài thêm ODBC driver, và khi Power BI giữ kết nối thì Mage/dbt không ghi được). Vì vậy dữ liệu được xuất ra Parquet, đọc bằng connector Parquet có sẵn của Power BI Desktop. Fact (~85 triệu dòng) không được xuất: báo cáo dùng 5 mart đã tổng hợp (xem [olap.md](olap.md)).

> **File bàn giao chính thức:** [`powerbi/dashboard/NYC_Taxi_Dashboard.pbit`](../../powerbi/dashboard/NYC_Taxi_Dashboard.pbit). Mở file này bằng Power BI Desktop. PBIP/PBIR chỉ là định dạng trung gian để chỉnh sửa cục bộ, không lưu trên Git.

File trong repo:

| File | Nội dung |
|---|---|
| `powerbi/scripts/export_bi.py` | Xuất 5 mart + 7 Dimension ra `data/bi/*.parquet` (+ `_manifest.json` có số dòng, sha256 từng file), chế độ read_only. **Cả bộ hoặc không gì cả (#17):** xuất đủ vào `data/bi/.staging`, kiểm số dòng rồi mới công bố cả bộ, manifest sau cùng; lỗi khi xuất thì `data/bi` giữ nguyên bộ cũ; lỗi khi công bố (vd Power BI đang khóa file) thì khôi phục bộ cũ. Công bố đi theo nhật ký `data/bi/.publish_journal.json`: trước khi đổi file, nhật ký được ghi nguyên tử (ghi + fsync file `.tmp` rồi `os.replace`, nên không bao giờ là JSON dở dang), xóa nhật ký khi bộ mới vào đủ (điểm chốt), sau đó mới xóa `.backup`. Nếu tiến trình bị ngắt giữa chừng (Ctrl+C, kill, mất điện), lần chạy sau thấy nhật ký và trả về nguyên bộ cũ trước khi làm gì khác. Chỉ khôi phục: `export_bi.py --recover-only`. **Không refresh Power BI trong lúc đang chạy export**: trong vài giây đổi tên file, Power BI có thể thấy bộ thiếu file. `--zip` (#21) đóng gói đúng bộ vừa công bố thành `data/bi/NYC_Taxi_PowerBI_<giờ VN>.zip` và đọc kiểm tra lại. Test: `tests/test_export_bi.py` |
| `powerbi/scripts/build_map_shapes.py` | Shapefile `data/reference/taxi_zones.zip` → `powerbi/map_shapes/taxi_zones.topojson` + `taxi_zone_centroids.csv` (đã commit sẵn, chỉ chạy lại khi shapefile đổi) |
| `powerbi/queries/*.pq` | Truy vấn Power Query (M), mỗi file một bảng |
| `powerbi/dax/measures.dax` | Toàn bộ measure DAX, dạng `DEFINE MEASURE` cho DAX query view |

## 1. Xuất dữ liệu

Chạy sau mỗi lần pipeline (ingest → `dbt build`) có dữ liệu mới, khi không có pipeline nào đang ghi:

```powershell
.\tasks.ps1 export-bi        # ~5 s, ghi data/bi/ (không commit)
.\tasks.ps1 build-map        # chỉ khi cần dựng lại file bản đồ (cần internet lần đầu để cài extension spatial)
```

Kết quả 06/12/2026: 12 file, ~210 MB (`mart_hourly_activity` 104 MB, `mart_trips_daily` 65 MB, `mart_routes_monthly` 39 MB, còn lại < 2 MB).

## 2. Mở và refresh PBIT trong Power BI Desktop

### 2.1 PBIT, RepoFolder và dữ liệu đầu vào
1. Sau khi pipeline có dữ liệu mới, chạy `.\tasks.ps1 export-bi` để tạo/cập nhật `data/bi/*.parquet`.
2. Bảo đảm `powerbi/map_shapes/taxi_zone_centroids.csv` có mặt trong repository; nếu cần dựng lại, chạy `.\tasks.ps1 build-map`.
3. Mở [`powerbi/dashboard/NYC_Taxi_Dashboard.pbit`](../../powerbi/dashboard/NYC_Taxi_Dashboard.pbit) bằng Power BI Desktop. Đây là template chính thức đã có report, model, queries, relationships và measures.
4. Khi được hỏi parameter hoặc trong **Transform data > Manage Parameters**, đặt `RepoFolder` (Type `Text`) thành đường dẫn thư mục gốc repository trên máy bạn, không có `\` ở cuối. PBIT không chứa đường dẫn máy cá nhân; cần cấu hình parameter trước khi refresh. Nội dung M tương đương ở `powerbi/queries/RepoFolder.pq`.
5. Chọn **Home > Refresh**. Nếu cần kiểm tra số dòng, đối chiếu với `data/bi/_manifest.json`; riêng `DimDate` ít hơn 1 dòng do đã bỏ dòng Unknown.

Các bảng dưới đây là tài liệu tham khảo nếu cần dựng lại hoặc chỉnh sửa model thủ công; khi mở PBIT hiện có, không cần tạo lại queries, relationships hay measures.

| Query | Nguồn | Xử lý thêm trong M |
|---|---|---|
| `DimDate` | `dimdate.parquet` | Bỏ dòng Unknown (`datesk = -1`); thêm `monthkey = year*100 + month` |
| `DimMonth` | từ `DimDate` | Một dòng mỗi tháng: `monthkey`, `year`, `quarter`, `month`, `monthname`, `monthstart`, `yearmonth`, `monthshort` (Jan…Dec) |
| `DimLocation` | `dimlocation.parquet` + `taxi_zone_centroids.csv` | Thêm `latitude`, `longitude` |
| `DimPaymentType` | `dimpaymenttype.parquet` | `paymenttypename`: tên hình thức thanh toán; thêm `paymentorder` (`Int64`, thứ tự hiển thị cố định: Credit card 1, Cash 2, Flex Fare 3, Dispute 4, No charge 5; các nhãn còn lại, gồm Unknown thật, 9) |
| `DimPassengerGroup` | `dimpassengergroup.parquet` | Thêm `passengerorder` (No passenger count, Unknown cuối) |
| `DimVendor`, `DimRateCode`, `DimDistanceGroup` | `dim*.parquet` | |
| `TripsDaily`, `HourlyActivity` | `mart_trips_daily`, `mart_hourly_activity` | |
| `RoutesMonthly` | `mart_routes_monthly` | Thêm `monthkey`; `route_key` = "mã đón → mã trả"; `route_display` = "khu vực đón (mã) → khu vực trả (mã)" |
| `TripProfile`, `MonthlyKPI` | `mart_trip_profile`, `mart_monthly_kpi` | Thêm `monthkey` |
| `MapMode` | Bảng tĩnh trong M (không đọc file) | Một cột `mode` kiểu `text` gồm `Pickup`, `Dropoff`; dùng cho slicer Map mode trên `Routes & Map`, measure `Zone Map Value` đọc `MapMode[mode]` để chọn chỉ tiêu lượt đón/trả; **không tạo quan hệ** |
| `RevenueComponent` | bảng tĩnh trong M (không đọc file) | 8 khoản doanh thu + `componentorder`, cho waterfall trang 7; **không tạo quan hệ** |
| `DataFreshness` (tùy chọn) | `data/bi/_manifest.json` | Một dòng: thời điểm xuất dữ liệu (UTC và giờ VN), cho card "Data as of" (mục 6); **không tạo quan hệ** |

### 2.2 Quan hệ (tham khảo khi dựng model thủ công)

Tất cả là một-nhiều (1 → *), lọc một chiều từ Dimension sang mart. Tắt **Autodetect relationships** (File > Options > Current file > Data load) để Power BI không tự nối sai, rồi tạo tay:

| Từ (1) | Đến (*) | Ghi chú |
|---|---|---|
| `DimMonth[monthkey]` | `DimDate[monthkey]` | Slicer Năm/Tháng lọc DimDate, từ đó lọc mart ngày |
| `DimMonth[monthkey]` | `RoutesMonthly[monthkey]`, `TripProfile[monthkey]`, `MonthlyKPI[monthkey]` | |
| `DimDate[datesk]` | `TripsDaily[datesk]`, `HourlyActivity[datesk]` | |
| `DimLocation[locationsk]` | `TripsDaily[locationsk]` | |
| `DimLocation[locationsk]` | `RoutesMonthly[pickup_locationsk]` | Active |
| `DimLocation[locationsk]` | `RoutesMonthly[dropoff_locationsk]` | **Inactive** (measure `Zone Dropoffs` bật bằng `USERELATIONSHIP`) |
| `DimVendor[vendorsk]` | `TripsDaily[vendorsk]` | |
| `DimPaymentType[paymenttypesk]` | `TripsDaily[paymenttypesk]`, `TripProfile[paymenttypesk]` | |
| `DimRateCode[ratecodesk]` | `TripsDaily[ratecodesk]`, `TripProfile[ratecodesk]` | |
| `DimPassengerGroup[passengergroupsk]` | `TripProfile[passengergroupsk]` | |
| `DimDistanceGroup[distancegroupsk]` | `TripProfile[distancegroupsk]` | |

`HourlyActivity` có cột `borough` riêng (quận của điểm đón hoặc trả theo vai trò), không nối DimLocation.

### 2.3 Thiết lập cột (tham khảo khi dựng model thủ công)
- **Mark as date table:** chọn `DimDate` > Table tools > Mark as date table > cột `fulldate` (cần cho các measure dùng `SAMEPERIODLASTYEAR`, ví dụ `Card Share Change (pp)`, `Pickup Revenue YoY %`).
- **Sort by column:** `DimDate[monthname]`, `DimMonth[monthname]` và `DimMonth[monthshort]` theo `month`; `DimDate[dayname]` và `HourlyActivity[dayname]` theo `dayofweek`; `HourlyActivity[monthname]` theo `month`; `HourlyActivity[timeslot]` theo `hour`; `DimMonth[yearmonth]` theo `monthkey`; `DimPaymentType[paymenttypename]` theo `paymentorder`; `DimPassengerGroup[passengergroupname]` theo `passengerorder`; `DimDistanceGroup[distancegroupname]` theo `distancegroupsk`; `RevenueComponent[component]` theo `componentorder`.
- **Ẩn** (Hide in report view) mọi cột `*sk`, `monthkey`, và các cột thuộc tính trùng trong mart (`year`, `month`, `borough`, `vendorname`... của `TripsDaily`) để người xem luôn dùng cột của Dimension: tránh slicer chỉ lọc được một mart.
- **Data category:** `DimLocation[latitude]` = Latitude, `[longitude]` = Longitude; `DimLocation[borough]` = State or Province (tùy chọn).

### 2.4 Measures (tham khảo khi dựng model thủ công)
1. Mở **DAX query view** (biểu tượng thứ tư ở thanh bên trái).
2. Dán toàn bộ `powerbi/dax/measures.dax`, bấm **Run**: kết quả `EVALUATE` cuối file phải là `Trips` = 85.745.246 (bằng `Profile Trips`, `Route Trips`, `Pickup Trips`, `KPI Trips`).
3. Bấm **Update model with changes** để thêm toàn bộ measure vào model.
4. Đặt định dạng (Measure tools > Format): `%` cho các measure có `%`, `Share`, `Tip Rate`; tiền tệ USD cho `Revenue`, `Amount`, `per Trip` (tiền); số nguyên có dấu phân cách cho `Trips`, `Passengers`. `Trips (Matrix)` dùng `COALESCE` để hiển thị 0 cho tổ hợp Borough × Payment Method không có giao dịch; không dùng measure này thay `Trips` ở nơi khác.

## 3. Các trang báo cáo

> Bảng dưới đây mô tả dashboard trong [`powerbi/dashboard/NYC_Taxi_Dashboard.pbit`](../../powerbi/dashboard/NYC_Taxi_Dashboard.pbit), template chính thức được lưu trên Git. PBIP/PBIR và các sidecar chỉ là định dạng trung gian trên máy cá nhân, không dùng làm file bàn giao hoặc commit lên repository.

Slicer không giống nhau trên mọi trang; dùng đúng trường được liệt kê cho từng trang.

| Trang thực tế | Câu | Visual và trường/measure trong PBIT |
|---|---|---|
| **Overview** | A1, A6, A8 | KPI `Trips`, `Passengers`, `Revenue`, `Avg Revenue per Trip`; biểu đồ `Monthly Trips`, `Monthly Revenue (USD)` và passenger totals; bảng `Activity by Borough (pickup)` dùng `DimLocation[borough]`, `Trips`, `Revenue`, `Passengers`, `Avg Revenue per Trip`, `Revenue Share`. Slicers: `DimMonth[year]`, `DimMonth[yearmonth]`, `DimLocation[borough]`. |
| **Revenue by Zone & Vendor** | A2, B5b | `Revenue by Borough > Zone and Vendor`: hàng `HourlyActivity[borough]`, `[zone]`; cột `HourlyActivity[vendorname]`; giá trị `Pickup Revenue (Borough)`. Các visual khác dùng measure pickup theo Borough, Zone, Hour hoặc Year-Month; B5b gồm matrix Borough × Year-Month và doanh thu pickup theo giờ. `Pickup Revenue YoY %` dùng cùng filter context hoạt động và `DimDate[fulldate]`. Slicers: `DimDate[fulldate]`, `DimLocation[borough]`, `HourlyActivity[vendorname]`, `[hour]`, `[zone]`. |
| **Payment Methods** | A3 | Matrix `Trips by Borough and Payment Method`: hàng `DimLocation[borough]`, cột `DimPaymentType[paymenttypename]`, giá trị `TripsDaily[Trips (Matrix)]`; 5 Borough và danh mục thanh toán được giữ lại, tổ hợp rỗng hiện 0, Grand Total loại các location không thuộc Borough. Cùng trang còn có `Monthly share of trips by payment type` và `Payment mix by borough (pickup)`. Slicers: `DimMonth[year]`, `[yearmonth]`, `DimLocation[borough]`. |
| **Pickup & Dropoff Timing** | A4 | Ma trận ngày trong tuần × giờ và hai biểu đồ pickup/dropoff theo giờ, Year-Month dùng `Pickups (Borough)`/`Dropoffs (Borough)` để Borough slicer lọc đúng vai trò; `Avg Daily Net Pickups` theo giờ/Borough. Slicers: `DimMonth[year]`, `[yearmonth]`, `DimLocation[borough]`. |
| **Trip Profile** | A5, B1 | Matrix: hàng `TripProfile[ratecodename]`, `[passengergroupname]`; cột `[distancegroupname]`; giá trị `Profile Trips`. Bảng `Rate code summary` dùng các measure Profile, gồm `Profile Valid Speed Trips`; B1 speed là `SUM(valid_speed_distance) / SUM(valid_speed_hours)` trên cùng tập chuyến hợp lệ. Biểu đồ `Card tip rate by trip distance` dùng `Profile Avg Tip Rate`, tooltip có `Profile Avg Speed (mph)` và `Profile Trips`. Slicers: `TripProfile[pickup_borough]`, `DimMonth[year]`, `[yearmonth]`. |
| **Routes & Map** | A7, B5a | `Busiest routes`: `RoutesMonthly[route_display]`, `Route Trips`, `Route Trip Share`, `Route Avg Duration (min)`, `Route Avg Revenue per Trip`; Top 10 theo chuyến. `Route Trip Share` loại filter dòng `route_display` và filter Top 10 `route_key` khỏi mẫu số nhưng giữ slicers. `route_key` là cặp LocationID có hướng; `route_display` chỉ là nhãn. Shape Map dùng `DimLocation[locationid]`, `Zone Map Value`, tooltip Pickup/Dropoff; slicers `DimMonth[year]`, `[yearmonth]`, `DimLocation[borough]`, `MapMode[mode]`. |
| **Trends & Comparisons** | B2, B3, B4 | B2 `June vs May revenue change by pickup borough`: `Revenue June vs May`, tooltip May/June revenue và tỷ lệ; chọn một `DimMonth[year]`, bỏ `N/A`, `Unknown`, `EWR`. B3 waterfall `Component per Trip Change` theo `RevenueComponent[component]`. B4 `Revenue & Trips: MoM and YoY growth by month and year`: trục `DimMonth[yearmonth]`, hiển thị tỷ lệ Revenue/Trips MoM và YoY; tooltip có kỳ hiện tại, kỳ gốc và chênh lệch. Slicers: `DimMonth[year]`, `[yearmonth]`, `DimLocation[borough]`. Visual `Monthly revenue, 2025 vs 2024` riêng biệt (không phải B2) hiện vẫn có visual filter cố định 2024/2025 và không theo Year slicer. |

## 4. Bản đồ Taxi Zone (B5)

**Shape map** (tô màu từng khu vực):
1. File > Options > Preview features: bật **Shape map visual**, khởi động lại Power BI nếu được yêu cầu.
2. Trong dashboard, **Location** = `DimLocation[locationid]`, màu = `RoutesMonthly[Zone Map Value]`; slicer `MapMode[mode]` chuyển Pickup/Dropoff. Tooltip có `Zone Pickups` và `Zone Dropoffs`; `Zone Net Inflow` chỉ là thông tin tooltip, không phải thước đo màu.
3. Format > Map settings > Map type: **Custom map** > Add map type: chọn `powerbi/map_shapes/taxi_zones.topojson`.
4. Mục **View map keys** phải hiện danh sách `LocationID`; nếu khóa không khớp (bản đồ xám), đổi Location sang `DimLocation[locationid]` kiểu Text.

LocationID 264/265 không có geometry trong TopoJSON và được đánh dấu `isonmap=false`; không tạo geometry thay thế. B5b là các visual doanh thu theo borough/thời gian trên trang **Revenue by Zone & Vendor**, không phải visual map; Shape Map trên trang **Routes & Map** là B5a.

## 5. Đối chiếu số liệu

Sau khi dựng xong, kiểm tra các giá trị sau (tính từ DuckDB ngày 18/11/2026, toàn kỳ 2024–2025, không lọc). PBIT mở ra mặc định gồm cả 2024 và 2025; nếu đang chọn năm hoặc ngày thì bỏ chọn trước khi so:

| Kiểm tra | Giá trị đúng |
|---|---|
| `Trips` (= `Profile Trips` = `Route Trips` = `Pickup Trips` = `KPI Trips`) | 85.745.246 |
| `Revenue` | 2.475.529.050,41 USD |
| `Avg Revenue per Trip` | 28,87 USD |
| `Avg Speed (mph)` | 10,94 |
| `Avg Tip Rate` | 21,88% |
| `Revenue` theo quận | Manhattan 1.821,55 triệu; Queens 559,73 triệu; Brooklyn 66,30 triệu |
| Matrix Borough × Payment Method | Grand Total 5 Borough 85.491.590 (toàn NYC 85.745.246); Bronx 480.000; Brooklyn 2.141.981; Manhattan 74.799.227; Queens 8.064.659; Staten Island 5.723 |
| Payment Method trong 5 Borough | Credit card 60.836.686; Cash 9.739.145; Flex Fare 13.518.959; Dispute 998.597; No charge 398.201; Unknown 2 |
| Giờ cao điểm đón (`Pickup Trips`) | 18h: 6.121.334; 17h: 5.831.083 |
| Khu vực đón nhiều nhất (`Zone Pickups`) | 237 Upper East Side South 3.914.225; 161 Midtown Center 3.861.733; 132 JFK Airport 3.826.639 |
| B2 năm 2025 (ví dụ kiểm tra) | May: 4.201.783 trips, 123.319.399,64 USD; June: 3.978.324 trips, 117.898.926,26 USD; thay đổi revenue −4,40% |
| B2 năm 2024 (ví dụ kiểm tra) | May: 3.662.559 trips, 106.909.224,54 USD; June: 3.476.120 trips, 100.121.367,53 USD; thay đổi revenue −6,35% |
| B1 (`Profile Avg Tip Rate`, `Profile Avg Speed (mph)`) | Standard rate 23,69%, 10,35 mph; JFK 20,03%, 20,19 mph (vận tốc tổng thể = tổng dặm / tổng giờ) |

Lệch so với bảng này thường do: thiếu quan hệ hoặc quan hệ sai chiều, slicer đang lọc, hoặc cộng `HourlyActivity` không lọc vai trò.

## 6. Lưu và cập nhật

- **Refresh** sau khi pipeline chạy lại (`.\tasks.ps1 e2e`, hoặc chỉ `.\tasks.ps1 export-bi`): Home > Refresh trong Power BI.
- **Card "Data as of"** (tùy chọn, cho người xem biết dữ liệu mới đến đâu). Truy vấn `powerbi/queries/DataFreshness.pq` đọc `exported_at_utc` trong `data/bi/_manifest.json`, giá trị do bước cuối của pipeline ghi.
  1. Transform data > New Source > Blank Query, đặt tên `DataFreshness`, dán nội dung file, Close & Apply. **Không tạo quan hệ.**
  2. Tạo measure này **trong bảng `DataFreshness`**: ở pane Data, chuột phải `DataFreshness` > **New measure**, dán công thức. Measure không nằm trong `measures.dax`, vì nếu dán cả file vào model chưa có bảng `DataFreshness` thì sẽ báo lỗi:
     ```dax
     Data As Of = "Data as of " & FORMAT ( MAX ( DataFreshness[exported_at_local] ), "yyyy-mm-dd HH:mm" ) & " (UTC+7)"
     ```
  3. Đặt Card ở góc trên bên phải mỗi trang, chỗ trống ngang hàng tiêu đề trang: Format > General > Properties: X `1024`, Y `16`, Width `240`, Height `36`. Tắt nền, viền, nhãn category; giá trị căn phải, chữ 9 pt, màu `#8A94A3`. Mép phải (1264) thẳng với mép phải các bảng rộng 1048 px. Làm ở một trang rồi copy (Ctrl+C / Ctrl+V) sang các trang khác; Power BI giữ nguyên vị trí. Không đặt ở cuối thanh bên trái: ô ghi chú đã chiếm từ y 552 đến hết trang.
- **File dashboard chính thức:** [`powerbi/dashboard/NYC_Taxi_Dashboard.pbit`](../../powerbi/dashboard/NYC_Taxi_Dashboard.pbit). Đặt parameter `RepoFolder` thành đường dẫn repository trên máy, bảo đảm `data/bi/*.parquet` và `powerbi/map_shapes/taxi_zone_centroids.csv` sẵn có, rồi chọn Home > Refresh. File `.pbix` chứa dữ liệu đã nạp (khoảng 125 MB) không đưa lên Git; PBIP/PBIR chỉ là định dạng chỉnh sửa cục bộ và không được commit.
