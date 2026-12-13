"""Ca kiểm thử cấu hình dùng chung (#32 kỳ phân tích, #35 mapping cột) trên thư mục và DuckDB tạm.

Chạy trong container Mage (vài giây, không đụng kho thật, không gọi mạng):
  docker compose exec -T mage python /home/src/tests/test_project_config.py

#32 Kỳ phân tích chỉ khai báo ở dbt/seeds/analysis_period.csv: đổi file là bộ nạp raw đổi theo
    (danh sách tháng, kiểm tên file, năm hợp lệ), không sửa code. File sai -> lỗi rõ ràng.
#35 Mapping cột Parquet -> raw ở dbt/seeds/raw_trip_column_mapping.csv: file nguồn đổi tên cột thì chỉ
    sửa CSV là nạp được; mapping sai kiểu, trùng cột, lệch bảng raw -> lỗi rõ ràng trước khi nạp.
Thoát mã 1 nếu có ca FAIL.
"""
import csv
import importlib.util
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SEEDS = os.path.join(ROOT, 'dbt', 'seeds')
WORK = tempfile.mkdtemp(prefix='config_test_')
os.environ['DUCKDB_PATH'] = os.path.join(WORK, 'test.duckdb')
os.environ['RAW_DATA_DIR'] = os.path.join(WORK, 'raw')
os.environ['DDL_DIR'] = os.path.join(ROOT, 'sql', 'ddl')
os.environ.pop('DUCKDB_TEMP_DIR', None)
os.makedirs(os.environ['RAW_DATA_DIR'])
sys.path.insert(0, os.path.join(ROOT, 'mage'))

from utils import project_config as C  # noqa: E402
from utils.duckdb_helpers import connect, init_schema  # noqa: E402

results = []


def check(name, ok, detail=''):
    results.append((name, ok))
    print(f'[{"PASS" if ok else "FAIL"}] {name}' + (f' | {detail}' if detail else ''))


def expect_error(name, fn, needle):
    try:
        fn()
    except (ValueError, FileNotFoundError) as e:
        check(name, needle in str(e), str(e))
        return
    check(name, False, 'không báo lỗi')


def seeds_dir(period=None, mapping_rows=None):
    """Thư mục seeds tạm: chép bản thật rồi ghi đè file cần đổi."""
    d = tempfile.mkdtemp(dir=WORK)
    for name in (C.PERIOD_FILE, C.MAPPING_FILE):
        shutil.copy(os.path.join(SEEDS, name), d)
    if period is not None:
        with open(os.path.join(d, C.PERIOD_FILE), 'w', encoding='utf-8', newline='') as f:
            f.write('start_month,end_month,description\n' + ''.join(f'{a},{b},x\n' for a, b in period))
    if mapping_rows is not None:
        with open(os.path.join(d, C.MAPPING_FILE), 'w', encoding='utf-8', newline='') as f:
            w = csv.DictWriter(f, ['target_column', 'source_column', 'data_type', 'required_from_month',
                                   'description'])
            w.writeheader()
            w.writerows(mapping_rows)
    return d


def real_mapping_rows():
    with open(os.path.join(SEEDS, C.MAPPING_FILE), encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f))


def load_loader(seeds):
    """Import bộ nạp với thư mục cấu hình cho trước (bộ nạp đọc cấu hình lúc import).

    Bộ nạp import module cấu hình qua `mage.utils...` hoặc `utils...` (hai đối tượng module khác nhau):
    đổi SEEDS_DIR ở mọi bản đã nạp, và biến môi trường cho bản sắp nạp.
    """
    os.environ['DBT_SEEDS_DIR'] = seeds
    for name in ('utils.project_config', 'mage.utils.project_config'):
        if name in sys.modules:
            sys.modules[name].SEEDS_DIR = seeds
    spec = importlib.util.spec_from_file_location(
        f'loader_{len(results)}', os.path.join(ROOT, 'mage', 'data_exporters', 'load_trips_to_raw.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ------------------------------------------------------------------ #32 kỳ phân tích
C.SEEDS_DIR = SEEDS
check('#32 file thật: kỳ 2024-01..2025-12', C.analysis_period() == ('2024-01', '2025-12'), str(C.analysis_period()))
L = load_loader(SEEDS)
check('#32 bộ nạp dùng kỳ từ file: 24 tháng', len(L.period_months()) == 24 and L.period_months()[0] == '2024-01'
      and L.period_months()[-1] == '2025-12')

L = load_loader(seeds_dir(period=[('2024-03-01', '2024-05-01')]))
check('#32 đổi file -> bộ nạp đổi theo (không sửa code)', L.period_months() == ['2024-03', '2024-04', '2024-05'],
      str(L.period_months()))
expect_error('#32 file ngoài kỳ mới bị từ chối', lambda: L.file_month('yellow_tripdata_2024-06.parquet'), 'ngoài kỳ')
check('#32 file trong kỳ mới được nhận', L.file_month('yellow_tripdata_2024-04.parquet') == '2024-04')
expect_error('#32 năm ngoài kỳ mới bị từ chối', lambda: L.select_months(year=2025), 'không hợp lệ')

for name, period, needle in [
    ('#32 hai dòng cấu hình', [('2024-01-01', '2024-12-01'), ('2025-01-01', '2025-12-01')], 'đúng 1 dòng'),
    ('#32 không phải ngày đầu tháng', [('2024-01-15', '2025-12-01')], 'ngày đầu tháng'),
    ('#32 tháng 13', [('2024-13-01', '2025-12-01')], 'ngày đầu tháng'),
    ('#32 đầu kỳ sau cuối kỳ', [('2025-01-01', '2024-12-01')], 'sau end_month'),
]:
    C.SEEDS_DIR = seeds_dir(period=period)
    expect_error(name, C.analysis_period, needle)

# ------------------------------------------------------------------ #35 mapping cột
C.SEEDS_DIR = SEEDS
target, optional = C.raw_trip_mapping()
check('#35 file thật: 20 cột, airport_fee đọc cột Airport_fee/airport_fee', len(target) == 20
      and target['airport_fee'] == ('airport_fee', 'DOUBLE'), f'{len(target)} cột')
check('#35 cbd_congestion_fee chỉ bắt buộc từ 2025-01', optional == {'cbd_congestion_fee': '2025-01'}, str(optional))

rows = real_mapping_rows()
bad_type = [dict(r, data_type='MONEY') if r['target_column'] == 'fare_amount' else r for r in rows]
C.SEEDS_DIR = seeds_dir(mapping_rows=bad_type)
expect_error('#35 kiểu không hợp lệ', C.raw_trip_mapping, 'MONEY')
dup = rows + [dict(rows[0])]
C.SEEDS_DIR = seeds_dir(mapping_rows=dup)
expect_error('#35 cột khai báo hai lần', C.raw_trip_mapping, 'hai lần')
inject = [dict(r, source_column='VendorID"; DROP TABLE x; --') if r['target_column'] == 'vendor_id' else r
          for r in rows]
C.SEEDS_DIR = seeds_dir(mapping_rows=inject)
expect_error('#35 tên cột chứa ký tự lạ bị chặn', C.raw_trip_mapping, 'không hợp lệ')

con = connect()
init_schema(con)
L = load_loader(seeds_dir(mapping_rows=[r for r in rows if r['target_column'] != 'tip_amount']))
expect_error('#35 mapping thiếu cột so với bảng raw', lambda: L.check_mapping_matches_table(con), 'tip_amount')
L = load_loader(seeds_dir(mapping_rows=[dict(r, data_type='VARCHAR') if r['target_column'] == 'trip_distance'
                                        else r for r in rows]))
expect_error('#35 mapping khác kiểu bảng raw', lambda: L.check_mapping_matches_table(con), 'trip_distance')
L = load_loader(SEEDS)
try:
    L.check_mapping_matches_table(con)
    check('#35 mapping thật khớp bảng raw (DDL)', True)
except ValueError as e:
    check('#35 mapping thật khớp bảng raw (DDL)', False, str(e))

# File nguồn đổi tên cột VendorID -> vendor_code: chỉ sửa source_column trong CSV là nạp được.
path = os.path.join(WORK, 'renamed.parquet')
con.execute(f"""
    copy (select 2 as vendor_code, timestamp '2025-01-05 10:00' as tpep_pickup_datetime,
                 timestamp '2025-01-05 10:20' as tpep_dropoff_datetime, 1::bigint as passenger_count,
                 2.5 as trip_distance, 1::bigint as RatecodeID, 'N' as store_and_fwd_flag,
                 132 as PULocationID, 236 as DOLocationID, 1::bigint as payment_type, 15.0 as fare_amount,
                 0.0 as extra, 0.5 as mta_tax, 3.0 as tip_amount, 0.0 as tolls_amount,
                 1.0 as improvement_surcharge, 22.0 as total_amount, 2.5 as congestion_surcharge,
                 0.0 as Airport_fee, 0.0 as cbd_congestion_fee) to '{path}' (format parquet)""")
L = load_loader(SEEDS)
expect_error('#35 mapping cũ: file đổi tên cột -> báo schema drift', lambda: L.build_insert_sql(con, path, '2025-01'),
             'vendor_id')
L = load_loader(seeds_dir(mapping_rows=[dict(r, source_column='vendor_code') if r['target_column'] == 'vendor_id'
                                        else r for r in rows]))
con.execute(L.build_insert_sql(con, path, '2025-01'), ['yellow_tripdata_2025-01.parquet', 1, path])
check('#35 sửa CSV (VendorID -> vendor_code): nạp được, vendor_id = 2',
      con.execute("select vendor_id from raw.yellow_tripdata").fetchall() == [(2,)])
con.close()

shutil.rmtree(WORK, ignore_errors=True)
passed = sum(ok for _, ok in results)
print(f'=== {passed}/{len(results)} PASS')
sys.exit(0 if passed == len(results) else 1)
