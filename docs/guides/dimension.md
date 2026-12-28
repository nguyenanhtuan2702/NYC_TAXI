# Dimension (DDS)

8 bảng Dimension của Star Schema, build bằng dbt-duckdb trong schema `dds` của file DuckDB. Model ở `dbt/models/dds/dimensions/`, đọc staging qua `ref()` (xem [staging.md](staging.md)). Thiết kế theo mục 3.3 của báo cáo.

## Chạy

```powershell
.\tasks.ps1 dbt-build dds.dimensions    # 8 bảng + test
.\tasks.ps1 dbt-build                   # toàn bộ (gồm snapshot SCD2 mà dim_location cần)
```

Mỗi Dimension là `materialized: table`: mỗi lần build tạo lại bảng, nên chạy lặp luôn cho cùng kết quả. `dim_location` đọc snapshot `snapshots.snap_taxi_zone_lookup`; nếu chỉ build `dds.dimensions` thì snapshot phải đã tồn tại (đã chạy `dbt build` toàn bộ hoặc `dbt snapshot` ít nhất một lần).

## Các bảng

| Model | Bảng | Surrogate key | Nguồn |
|---|---|---|---|
| `dim_date` | `dds.dimdate` | `YYYYMMDD` | sinh từ đầu kỳ phân tích tới hết tháng sau tháng cuối (seed `analysis_period`, #32): hiện 2024-01-01 → 2026-01-31 |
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
| `dimpassengergroup` | `NONE` (SK 0) | `passenger_count` NULL hoặc 0 (chủ yếu chuyến Flex Fare); Fact join bằng `CASE WHEN passenger_count > 0 THEN passenger_count ELSE 0 END` |
| | `SINGLE` (1), `SMALL` (2), `LARGE` (3) | 1; 2–4; 5–9999 |
| `dimdistancegroup` | `SHORT` (1), `MEDIUM` (2), `LONG` (3) | `[0, 2)` / `[2, 5]` / `(5, +∞)` miles (Fact dùng trần `+infinity`) |

**Biên nhóm cự ly (#37):** thêm hai cột `mininclusive`, `maxinclusive` để ghi rõ mỗi mốc có tính vào nhóm hay không:
- `mindistance` của LONG là 5 (trước đây 5,0001), kèm `mininclusive = false`;
- Fact tra theo cận dưới (`nextafter` cho cận mở), nên không còn khe hở giữa 5 và 5,0001;
- dữ liệu thật có tối đa 2 chữ số thập phân: 0 chuyến rơi vào khe cũ, kết quả nhóm không đổi.

Không dùng `BETWEEN mindistance AND maxdistance` vì cách đó tạo khe giữa các nhóm.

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
- **Chính sách hiệu lực (#37):** `ValidFrom` của phiên bản mới là thời điểm chạy snapshot, không phải ngày TLC đổi khu vực (nguồn không có ngày hiệu lực). Chuyến đón trước thời điểm đó vẫn gắn phiên bản cũ, kể cả khi `--full-refresh`.
- **Khu vực bị xóa khỏi nguồn (#37):** snapshot dùng `hard_deletes: ignore`, nên phiên bản hiện hành được giữ nguyên (không đóng). Chuyến về sau có ID đó vẫn tra được khóa.
- **Giới hạn 99 phiên bản (#37):** `LocationSK = LocationID*100 + VersionNo`, mỗi ID có dải 01..99. Phiên bản 100 của zone 132 ra 13300 (lấn sang dải của zone 133, chưa trùng). Phiên bản 101 ra 13301, trùng với zone 133 phiên bản 1. Test scd2 FAIL ngay khi có `VersionNo > 99`.
- **Test:** `dbt/tests/dimensions/assert_dim_location_scd2_valid.sql` kiểm tra:
  - mỗi `LocationID` có đúng một bản hiện hành;
  - các phiên bản nối liền nhau;
  - `VersionNo ≤ 99`.
- **Kịch bản đổi zone (#34)** trong `tests/test_dbt_scenarios.py`: đổi tên zone 132 rồi chạy snapshot, kết quả:
  - 13201 đóng đúng lúc 13202 mở, 13202 hiện hành tới 9999-12-31;
  - chuyến cũ giữ 13201, kể cả khi full refresh;
  - thời điểm sau khi đổi tra ra 13202.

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
