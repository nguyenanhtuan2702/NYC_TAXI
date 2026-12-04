# Dimension (DDS)

8 bảng Dimension của Star Schema, build bằng dbt-duckdb trong schema `dds` của file DuckDB. Model ở `dbt/models/dds/dimensions/`, đọc staging qua `ref()` (xem [staging.md](staging.md)). Thiết kế theo `docs/data_modeling/modeling.pdf`.

## Chạy

```powershell
.\tasks.ps1 dbt-build dds.dimensions    # 8 bảng + test
.\tasks.ps1 dbt-build                   # toàn bộ (gồm snapshot SCD2 mà dim_location cần)
```

Mỗi Dimension là `materialized: table`: mỗi lần build tạo lại bảng, nên chạy lặp luôn cho cùng kết quả. `dim_location` đọc snapshot `snapshots.snap_taxi_zone_lookup`; nếu chỉ build `dds.dimensions` thì snapshot phải đã tồn tại (đã chạy `dbt build` toàn bộ hoặc `dbt snapshot` ít nhất một lần).

## Các bảng

| Model | Bảng | Surrogate key | Nguồn |
|---|---|---|---|
| `dim_date` | `dds.dimdate` | `YYYYMMDD` | sinh 2024-01-01 → 2026-01-31 |
| `dim_time` | `dds.dimtime` | `hour*100 + minute` | sinh 24 × 60 phút |
| `dim_location` | `dds.dimlocation` | `LocationID*100 + VersionNo` | snapshot Zone Lookup (SCD Type 2); `IsOnMap` = có hình trên bản đồ (1–263) |
| `dim_vendor` | `dds.dimvendor` | = `VendorID` | từ điển TLC 2025 (1, 2, 6, 7) + mã có trong chuyến đi; mã lạ → Unmapped code |
| `dim_payment_type` | `dds.dimpaymenttype` | = `PaymentTypeID` | mã có trong chuyến đi; 0 → Flex Fare; mã lạ → Unmapped code |
| `dim_rate_code` | `dds.dimratecode` | = `RateCodeID` | mã có trong chuyến đi; 99 → Unknown; NULL → -2 Missing code |
| `dim_passenger_group` | `dds.dimpassengergroup` | 0..3 | tĩnh |
| `dim_distance_group` | `dds.dimdistancegroup` | 1..3 | tĩnh |

**SK sinh ổn định từ khóa tự nhiên**, không dùng số tự tăng. Nhờ vậy build lại Dimension không làm lệch khóa của các dòng Fact đã nạp incremental.

Nhãn hiển thị (tên nhóm, tên hãng...) bằng tiếng Anh vì dashboard dùng tiếng Anh.

### Nhóm tĩnh

| Bảng | Nhóm | Khoảng |
|---|---|---|
| `dimpassengergroup` | `NONE` (SK 0) | `passenger_count` NULL hoặc 0 (chủ yếu chuyến Flex Fare); Fact join bằng `coalesce(passenger_count, 0)` |
| | `SINGLE` (1), `SMALL` (2), `LARGE` (3) | 1; 2–4; 5–9999 |
| `dimdistancegroup` | `SHORT` (1), `MEDIUM` (2), `LONG` (3) | `mindistance` 0 / 2 / 5,0001 (miles, `NUMERIC(10,4)`) |

Fact tra nhóm cự ly theo khoảng nửa mở `[mindistance, mindistance của nhóm kế tiếp)`, không dùng `BETWEEN mindistance AND maxdistance`, nên không có khe hở giữa 1,9999 và 2,0 hay 5,0 và 5,0001. Cột `maxdistance` chỉ để hiển thị.

`DimDate` chạy tới 2026-01-31 vì 759 chuyến đón cuối 2025 trả khách trong tháng 01/2026 (muộn nhất 05/01/2026). Không có chuyến nào **đón** trong năm 2026.

## Tách các trường hợp Unknown (#30)

Trước #30, ba trường hợp khác nhau cùng mang nhãn `Unknown`: thiếu mã, mã chưa ánh xạ và khu vực ngoài vùng bản đồ. Giờ mỗi trường hợp có nhãn riêng:

| Trường hợp | Dòng Dimension | Nhãn | Fact gán |
|---|---|---|---|
| Mã có trong từ điển TLC | SK = mã gốc | tên theo TLC 2025: vendor 1 Creative Mobile Technologies, 2 Curb Mobility, 6 Myle Technologies, 7 Helix; payment 0 Flex Fare, 5 Unknown; ratecode 99 Unknown (chính TLC ghi "không rõ") | join theo mã |
| Mã không âm có trong nguồn nhưng ngoài từ điển | SK = mã gốc | `Unmapped code` | join theo mã |
| Mã nguồn âm (vd -1, -2: trùng SK đặc biệt) | SK = -3 (vendor, payment, ratecode, location) | `Unmapped code` | `-3` |
| Mã khu vực không có trong Zone Lookup | SK = -3 | `Unmapped code` | `-3` |
| Mã NULL trong nguồn | SK = -2 (vendor, payment, ratecode, location) | `Missing code` | `-2` |
| Khóa mồ côi (lỗi tích hợp) | SK = -1 (mọi Dimension) | `Unknown` | `COALESCE(sk, -1)` |
| Khu vực ngoài vùng bản đồ | 264 (Unknown), 265 (Outside of NYC) giữ tên của Zone Lookup | `IsOnMap = false` | join theo mã |

```sql
case vendor_id
    when 1 then 'Creative Mobile Technologies'
    when 2 then 'Curb Mobility'
    when 6 then 'Myle Technologies'
    when 7 then 'Helix'
    else 'Unmapped code'
end as vendorname
```

`ratecode_id` NULL không còn bị quy về 99: 13,5 triệu chuyến Flex Fare (mã giá NULL) giờ là `Missing code`, tách khỏi 1,27 triệu chuyến mã 99.

Phép nối của Fact chỉ khớp dòng Dimension có SK/mã ≥ 0, nên mã nguồn -1, -2 không bao giờ rơi nhầm vào `Unknown`/`Missing code`; `Missing code` chỉ dành cho NULL. Unit test `ut_fact_unknown_split` (`dbt/models/dds/facts/schema.yml`) kiểm tra NULL, -1, -2, mã dương lạ và mã hợp lệ cho cả 5 khóa.

Dòng `SK = -1` vẫn có ở cả 8 Dimension; Fact phải có **0 dòng mang khóa -1** ở cả 11 khóa (QA `FACT-KEY-01`). Test `assert_unknown_member_exists` kiểm tra dòng -1 ở mọi Dimension, dòng -2 và -3 ở DimVendor, DimPaymentType, DimRateCode, DimLocation.

## DimLocation: SCD Type 2

- **Nguồn:** snapshot `snapshots.snap_taxi_zone_lookup` (`dbt/snapshots/snap_taxi_zone_lookup.yml`, `strategy: check` trên `borough`, `zone`, `service_zone`).
- **Mỗi phiên bản một dòng:** `LocationSK = LocationID*100 + VersionNo` (vd 13201), `ValidFrom` (phiên bản 1 = 1900-01-01), `ValidTo` (hiện hành = 9999-12-31), `IsCurrent`.
- **Fact tra khóa** theo `LocationID` và giờ đón/trả nằm trong `[ValidFrom, ValidTo)`. Khi khu vực đổi tên, chuyến đã nạp vẫn giữ phiên bản cũ.
- **Giới hạn:** `ValidFrom` của phiên bản mới là thời điểm chạy snapshot, không phải ngày TLC đổi khu vực (nguồn không có ngày hiệu lực).
- **Test:** `dbt/tests/dimensions/assert_dim_location_scd2_valid.sql` (một bản hiện hành mỗi `LocationID`, các phiên bản nối liền nhau).

## Kết quả (04/12/2026 sau #30, 24 tháng)

| Bảng | Số dòng |
|---|---:|
| `dimdate` | 763 (762 ngày + Unknown) |
| `dimtime` | 1.441 |
| `dimlocation` | 268 (265 khu vực + −1, −2, −3) |
| `dimvendor` | 7 |
| `dimpaymenttype` | 9 |
| `dimratecode` | 10 |
| `dimpassengergroup` | 5 |
| `dimdistancegroup` | 4 |

Mọi test PASS. Đo trên DuckDB, mỗi Dimension đọc `SELECT DISTINCT` từ staging mất 0,6–1,6 s.
