"""Ca kiểm thử luồng nạp raw (#18, #24, #25) trên một DuckDB tạm: không đụng kho thật, không gọi mạng.

Chạy trong container Mage:
  docker compose exec -T mage python /home/src/tests/test_ingest_edge_cases.py

- #25: tên file/tháng sai, năm ngoài kỳ, khoảng ngược, tập chọn rỗng -> lỗi rõ ràng
  (không "thành công với 0 file"); tải lại lỗi -> bản local cũ còn nguyên.
- #18: lỗi sau INSERT, trước commit -> raw, log SUCCESS và source_file_meta cùng không đổi;
  log FAILED ghi sau rollback.
- #24: chuỗi SUCCESS -> FAILED -> retry: file có lượt cuối FAILED không còn được coi là xong.
  HEAD lỗi -> UNVERIFIED (không phải UNCHANGED); kích thước đổi -> CHANGED.
Thoát mã 1 nếu có ca FAIL.
"""
import importlib.util
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORK = tempfile.mkdtemp(prefix='ingest_test_')
RAW = os.path.join(WORK, 'raw')
os.makedirs(RAW)
os.environ['DUCKDB_PATH'] = os.path.join(WORK, 'test.duckdb')
os.environ['RAW_DATA_DIR'] = RAW
os.environ['DDL_DIR'] = os.path.join(ROOT, 'sql', 'ddl')
os.environ.pop('DUCKDB_TEMP_DIR', None)
sys.path.insert(0, os.path.join(ROOT, 'mage'))

spec = importlib.util.spec_from_file_location(
    'load_trips_to_raw', os.path.join(ROOT, 'mage', 'data_exporters', 'load_trips_to_raw.py'))
L = importlib.util.module_from_spec(spec)
spec.loader.exec_module(L)
from utils.duckdb_helpers import connect, init_schema  # noqa: E402

FILE = 'yellow_tripdata_2025-01.parquet'
results = []


def check(name, ok, detail=''):
    results.append((name, ok))
    print(f'[{"PASS" if ok else "FAIL"}] {name}' + (f' | {detail}' if detail else ''))


def expect_value_error(name, fn, needle):
    try:
        fn()
    except ValueError as e:
        check(name, needle in str(e), str(e))
        return
    check(name, False, 'không báo lỗi')


def make_parquet(con, path, n):
    con.execute(f"""
        copy (
            select 1 as VendorID,
                   timestamp '2025-01-05 10:00' + to_minutes(i::int) as tpep_pickup_datetime,
                   timestamp '2025-01-05 10:20' + to_minutes(i::int) as tpep_dropoff_datetime,
                   1::bigint as passenger_count, 2.5 as trip_distance, 1::bigint as RatecodeID,
                   'N' as store_and_fwd_flag, 132 as PULocationID, 236 as DOLocationID,
                   1::bigint as payment_type, 15.0 as fare_amount, 0.0 as extra, 0.5 as mta_tax,
                   3.0 as tip_amount, 0.0 as tolls_amount, 1.0 as improvement_surcharge,
                   22.0 as total_amount, 2.5 as congestion_surcharge, 0.0 as Airport_fee,
                   0.0 as cbd_congestion_fee
            from range({n}) t(i)
        ) to '{path}' (format parquet)""")


def scalar(con, sql, params=None):
    return con.execute(sql, params or []).fetchone()[0]


# ------------------------------------------------------------------ #25 kiểm đầu vào
expect_value_error('#25 tháng 13', lambda: L.file_month('yellow_tripdata_2024-13.parquet'), 'không hợp lệ')
expect_value_error('#25 tháng 00', lambda: L.file_month('yellow_tripdata_2024-00.parquet'), 'không hợp lệ')
expect_value_error('#25 file ngoài kỳ (2026-01)', lambda: L.file_month('yellow_tripdata_2026-01.parquet'),
                   'ngoài kỳ')
expect_value_error('#25 năm ngoài kỳ', lambda: L.select_months(year=2023), 'không hợp lệ')
expect_value_error('#25 tháng thiếu số 0 (2024-1)', lambda: L.select_months(start_month='2024-1'),
                   'không hợp lệ')
expect_value_error('#25 khoảng ngược', lambda: L.select_months(start_month='2025-03', end_month='2025-01'),
                   'ngược')
expect_value_error('#25 tập chọn rỗng', lambda: L.select_months(year=2024, start_month='2025-01'),
                   'Không có tháng')
check('#25 mặc định đủ 24 tháng', len(L.select_months()) == 24)
check('#25 year + start_month', L.select_months(year=2025, start_month='2025-11') == ['2025-11', '2025-12'])
expect_value_error('#25 tham số sai dừng trước khi nạp',
                   lambda: L.load_trips_to_raw(file_name='ALL', start_month='2025-03', end_month='2025-01'),
                   'ngược')

con = connect()
init_schema(con)
local = os.path.join(RAW, FILE)
make_parquet(con, local, 3)

# Không gọi mạng: HEAD giả lập.
L.remote_metadata = lambda f, timeout=30: (None, 'HEAD lỗi: giả lập')

# ------------------------------------------------------------------ nạp lần đầu
L.load_one(con, FILE)
first_batch = scalar(con, 'select batch_id from control.source_file_meta where source_file_name = ?', [FILE])
check('Nạp lần đầu SUCCESS', scalar(con, 'select count(*) from raw.yellow_tripdata') == 3)
check('Bằng chứng phiên bản LOCAL_FILE',
      scalar(con, 'select evidence from control.source_file_meta where source_file_name = ?', [FILE])
      == 'LOCAL_FILE')

# ------------------------------------------------------------------ #18 lỗi trước commit
make_parquet(con, local, 5)
real_save = L.save_metadata


def broken_save(*a, **k):
    raise RuntimeError('giả lập lỗi khi ghi metadata (trước commit)')


L.save_metadata = broken_save
try:
    L.load_one(con, FILE)
    check('#18 lỗi trước commit phải báo lỗi', False)
except RuntimeError:
    pass
L.save_metadata = real_save
check('#18 raw giữ nguyên 3 dòng cũ', scalar(con, 'select count(*) from raw.yellow_tripdata') == 3)
check('#18 không có log SUCCESS thừa',
      scalar(con, "select count(*) from control.etl_control where status = 'SUCCESS'") == 1)
check('#18 metadata giữ phiên bản cũ',
      scalar(con, 'select batch_id from control.source_file_meta where source_file_name = ?', [FILE])
      == first_batch)
last = con.execute('select status, error_message from control.etl_control order by control_id desc limit 1'
                   ).fetchone()
check('#18 log FAILED ghi sau rollback', last[0] == 'FAILED' and 'giả lập' in last[1], str(last))

# ------------------------------------------------------------------ #24 SUCCESS -> FAILED -> retry
_, done = L.get_lset_month(con)
check('#24 lượt cuối FAILED -> chưa xong', FILE not in done)
L.load_one(con, FILE)
_, done = L.get_lset_month(con)
check('#24 retry SUCCESS -> xong', FILE in done and scalar(con, 'select count(*) from raw.yellow_tripdata') == 5)

# ------------------------------------------------------------------ #24 HEAD lỗi / đổi / không đổi
status, why = L.source_changed(con, FILE)
check('#24 HEAD lỗi -> UNVERIFIED', status == L.UNVERIFIED, why)
check('#24 ghi last_check_status UNVERIFIED',
      scalar(con, 'select last_check_status from control.source_file_meta where source_file_name = ?', [FILE])
      == 'UNVERIFIED')
size = os.path.getsize(local)
L.remote_metadata = lambda f, timeout=30: ({'etag': None, 'content_length': size, 'last_modified': None}, None)
status, why = L.source_changed(con, FILE)
check('#24 cùng kích thước -> UNCHANGED', status == L.UNCHANGED, why)
L.remote_metadata = lambda f, timeout=30: ({'etag': 'x', 'content_length': size + 10, 'last_modified': None}, None)
status, why = L.source_changed(con, FILE)
check('#24 kích thước đổi -> CHANGED', status == L.CHANGED, why)

# ------------------------------------------------------------------ #25 tải lại lỗi giữ bản cũ
L.download_to_tmp = lambda f, max_retries=3: (None, None, 'giả lập lỗi mạng')
try:
    L.load_one(con, FILE, force_download=True)
    check('#25 tải lại lỗi phải báo lỗi', False)
except RuntimeError:
    pass
check('#25 tải lại lỗi: file local cũ còn nguyên', os.path.exists(local) and os.path.getsize(local) == size)
check('#25 tải lại lỗi: raw không đổi', scalar(con, 'select count(*) from raw.yellow_tripdata') == 5)

# ------------------------------------------------------------------ #24 local A -> tải B lỗi -> chạy lại phải nạp B
FILE2 = 'yellow_tripdata_2025-02.parquet'
local2 = os.path.join(RAW, FILE2)
make_parquet(con, local2, 3)                                    # bản A trên máy
L.load_one(con, FILE2)                                          # A đã nạp SUCCESS
size_a = os.path.getsize(local2)
con.close()

L.remote_metadata = lambda f, timeout=30: ({'etag': 'B', 'content_length': size_a + 100,
                                            'last_modified': None}, None)  # nguồn đã có bản B
L.download_to_tmp = lambda f, max_retries=3: (None, None, 'giả lập lỗi mạng')
try:
    L.load_trips_to_raw(file_name='ALL', start_month='2025-02', end_month='2025-02')
    check('#24 tải B lỗi phải báo lỗi', False)
except RuntimeError:
    pass


def download_b(f, max_retries=3):
    tmp = os.path.join(RAW, f + '.tmp')
    c = connect()
    make_parquet(c, tmp, 7)                                     # bản B có 7 dòng
    c.close()
    return tmp, {'etag': 'B', 'content_length': os.path.getsize(tmp), 'last_modified': None}, None


calls = []
L.remote_metadata = lambda f, timeout=30: (None, 'HEAD lỗi: giả lập')  # lượt chạy lại còn gặp HEAD lỗi
L.download_to_tmp = lambda f, max_retries=3: (calls.append(f), download_b(f))[1]
L.load_trips_to_raw(file_name='ALL', start_month='2025-02', end_month='2025-02')

con = connect()
check('#24 chạy lại: phải tải lại bản mới', calls == [FILE2], str(calls))
check('#24 chạy lại: raw là bản B (7 dòng)',
      scalar(con, 'select count(*) from raw.yellow_tripdata where source_file_name = ?', [FILE2]) == 7)
meta2 = con.execute('select etag, evidence, last_check_status from control.source_file_meta '
                    'where source_file_name = ?', [FILE2]).fetchone()
check('#24 chạy lại: metadata là bản B, hết chờ nạp lại', meta2 == ('B', 'DOWNLOAD', 'UNCHANGED'), str(meta2))
check('#24 chạy lại: file local đã thay bằng B',
      scalar(con, 'select count(*) from read_parquet(?)', [local2]) == 7)

# Mô phỏng dừng sau commit CHANGED, trước khi tải hoặc ghi thêm log.
file3 = 'yellow_tripdata_2024-01.parquet'
make_parquet(con, os.path.join(RAW, file3), 3)
L.load_one(con, file3)
L.mark_pending_reload(con, file3)
lset, done = L.get_lset_month(con)
check('#24 SUCCESS cũ + CHANGED: không vượt mốc LSET', lset is None and file3 not in done)
con.close()

calls.clear()
L.load_trips_to_raw(file_name='ALL', use_lset=True, end_month='2024-01')
con = connect()
check('#24 sau khi ngắt: tải lại file đang chờ', calls == [file3])
check('#24 sau khi ngắt: raw chứa 7 dòng bản B',
      scalar(con, 'select count(*) from raw.yellow_tripdata where source_file_name = ?', [file3]) == 7)
check('#24 sau khi ngắt: metadata đã xác nhận bản B',
      con.execute('select etag, evidence, last_check_status from control.source_file_meta '
                  'where source_file_name = ?', [file3]).fetchone() == ('B', 'DOWNLOAD', 'UNCHANGED'))
con.close()


# ------------------------------------------------------------------ #26 CSV zone lỗi
def load_module(name, rel):
    s = importlib.util.spec_from_file_location(name, os.path.join(ROOT, *rel.split('/')))
    m = importlib.util.module_from_spec(s)
    s.loader.exec_module(m)
    return m


ZL = load_module('load_zone_lookup', 'mage/data_loaders/load_zone_lookup.py')
ZE = load_module('export_zone_lookup', 'mage/data_exporters/export_zone_lookup.py')
ZE.export_zone_lookup(ZL.load_zone_lookup(
    zone_csv_path=os.path.join(ROOT, 'data', 'reference', 'taxi_zone_lookup.csv')))
con = connect()
check('#26 CSV thật nạp SUCCESS (265 khu vực)', scalar(con, 'select count(*) from raw.taxi_zone_lookup') == 265)
con.close()

HEADER = 'LocationID,Borough,Zone,service_zone\n'
bad_csvs = {
    'file rỗng hoàn toàn': ('', 'không có dòng'),
    'chỉ có header': (HEADER, 'không có dòng'),
    'sai header': ('ID,Borough,Zone,service_zone\n1,EWR,Newark Airport,EWR\n', 'thiếu cột'),
    'trùng LocationID': (HEADER + '1,EWR,Newark Airport,EWR\n1,Queens,Jamaica Bay,Boro Zone\n', 'trùng'),
    'borough chỉ có khoảng trắng': (HEADER + '1,   ,Newark Airport,EWR\n', 'borough trống'),
    'LocationID không phải số': (HEADER + 'abc,EWR,Newark Airport,EWR\n', 'không phải số'),
    # Lỗi ở bước đọc (loader tự ghi FAILED, exporter không chạy):
    'CSV hỏng (số cột lệch)': (HEADER + '1,EWR,Newark Airport,EWR\n2,Queens,Jamaica,Boro,x,y\n', 'ParserError'),
    'thiếu file': (None, 'FileNotFoundError'),
}
for case, (content, needle) in bad_csvs.items():
    path = os.path.join(WORK, 'bad_zone.csv')
    if content is None:
        path = os.path.join(WORK, 'khong_co_file.csv')
    else:
        with open(path, 'w', encoding='utf-8') as fh:
            fh.write(content)
    try:
        ZE.export_zone_lookup(ZL.load_zone_lookup(zone_csv_path=path))
        check(f'#26 {case}: phải báo lỗi', False)
        continue
    except RuntimeError:
        pass
    con = connect()
    status, msg = con.execute(
        "select status, error_message from control.etl_control where pipeline_name = 'ingest_zone_lookup' "
        'order by control_id desc limit 1').fetchone()
    check(f'#26 {case}: log FAILED có tên file và lý do',
          status == 'FAILED' and 'taxi_zone_lookup.csv' in msg and needle in msg, msg)
    check(f'#26 {case}: giữ lookup tốt gần nhất (265)',
          scalar(con, 'select count(*) from raw.taxi_zone_lookup') == 265)
    con.close()

shutil.rmtree(WORK, ignore_errors=True)
failed = [n for n, ok in results if not ok]
print(f'=== {len(results) - len(failed)}/{len(results)} PASS' + (f' | FAIL: {failed}' if failed else ''))
sys.exit(1 if failed else 0)
