"""Ca kiểm thử dbt end-to-end (#4, #34) trên một DuckDB tạm nhỏ: không đụng kho thật.

Chạy trong container Mage (~1-2 phút):
  docker compose exec -T mage python /home/src/tests/test_dbt_scenarios.py

#4  Fact thay đúng tập dòng của file nạp lại, kể cả tập rỗng:
    A (2 dòng hợp lệ) + B (1 dòng) -> nạp lại A với 0 dòng hợp lệ -> Fact không còn dòng nào của A;
    nạp lại A với 1 dòng -> đúng 1 dòng batch mới; chạy lại lần nữa không đổi; xóa B khỏi raw -> Fact
    không còn B; assert_fact_matches_staging PASS sau mỗi bước.
#34 Đủ 11 khóa ngoại trong YAML (dbt test trên Fact PASS) và luồng đổi zone (SCD2): đổi tên zone 132,
    chạy snapshot -> phiên bản 1 đóng đúng lúc phiên bản 2 mở, SK 13201/13202, chuyến cũ giữ 13201,
    thời điểm sau khi đổi tra ra 13202; assert_dim_location_scd2_valid PASS.
Thoát mã 1 nếu có ca FAIL.
"""
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORK = tempfile.mkdtemp(prefix='dbt_scenario_')
DB = os.path.join(WORK, 'scenario.duckdb')
os.environ['DUCKDB_PATH'] = DB
os.environ['DDL_DIR'] = os.path.join(ROOT, 'sql', 'ddl')
os.environ.pop('DUCKDB_TEMP_DIR', None)
sys.path.insert(0, os.path.join(ROOT, 'mage'))
from utils.duckdb_helpers import connect, init_schema  # noqa: E402

DBT_DIR = os.path.join(ROOT, 'dbt')
results = []


def check(name, ok, detail=''):
    results.append((name, ok))
    print(f'[{"PASS" if ok else "FAIL"}] {name}' + (f' | {detail}' if detail else ''))


def dbt(*args):
    cmd = ['dbt', *args, '--project-dir', DBT_DIR, '--profiles-dir', DBT_DIR,
           '--target-path', os.path.join(WORK, 'target'), '--log-path', os.path.join(WORK, 'logs')]
    out = subprocess.run(cmd, capture_output=True, text=True, env=os.environ.copy())
    if out.returncode != 0:
        print(out.stdout[-3000:], out.stderr[-2000:])
    return out.returncode == 0


def sql(query, params=None):
    con = connect()
    try:
        return con.execute(query, params or []).fetchall()
    finally:
        con.close()


def trip(file, row, batch, pickup='2024-01-10 08:00:00', valid=True):
    fare, total = (15.0, 22.0) if valid else (-5.0, -5.0)   # tiền âm -> DQ10 loại khỏi Fact
    return (1, pickup, pickup.replace('08:00', '08:20'), 1, 2.5, 1, 'N', 132, 236, 1,
            fare, 0.0, 0.5, 3.0, 0.0, 1.0, total, 2.5, 0.0, None, file, row, batch)


def load_raw_file(file, batch, rows):
    """Như loader: thay toàn bộ dòng của file bằng một batch mới."""
    con = connect()
    try:
        con.begin()
        con.execute('delete from raw.yellow_tripdata where source_file_name = ?', [file])
        con.executemany(
            'insert into raw.yellow_tripdata (vendor_id, tpep_pickup_datetime, tpep_dropoff_datetime, '
            'passenger_count, trip_distance, ratecode_id, store_and_fwd_flag, pu_location_id, do_location_id, '
            'payment_type, fare_amount, extra, mta_tax, tip_amount, tolls_amount, improvement_surcharge, '
            'total_amount, congestion_surcharge, airport_fee, cbd_congestion_fee, source_file_name, '
            'source_row_number, batch_id) values (' + ', '.join(['?'] * 23) + ')', rows)
        con.commit()
    finally:
        con.close()


def fact_by_file():
    return {f: (n, b) for f, n, b in sql(
        'select sourcefilename, count(*), max(batchid) from dds.facttaxitrip group by 1')}


A, B = 'yellow_tripdata_2024-01.parquet', 'yellow_tripdata_2024-02.parquet'

# ------------------------------------------------------------------ dựng kho tạm
con = connect()
init_schema(con)
con.executemany('insert into raw.taxi_zone_lookup (location_id, borough, zone, service_zone, '
                'source_file_name, batch_id) values (?, ?, ?, ?, ?, ?)',
                [(132, 'Queens', 'JFK Airport', 'Airports', 'taxi_zone_lookup.csv', 1),
                 (236, 'Manhattan', 'Upper East Side North', 'Yellow Zone', 'taxi_zone_lookup.csv', 1),
                 (264, 'Unknown', 'N/A', 'N/A', 'taxi_zone_lookup.csv', 1),
                 (265, 'N/A', 'Outside of NYC', 'N/A', 'taxi_zone_lookup.csv', 1)])
con.close()
load_raw_file(A, 1, [trip(A, 1, 1), trip(A, 2, 1)])
load_raw_file(B, 2, [trip(B, 1, 2, pickup='2024-02-10 08:00:00')])

# Snapshot đọc stage.stg_taxi_zone_lookup nên phải build view staging trước.
ok = (dbt('seed') and dbt('run', '--select', 'stg_taxi_zone_lookup') and dbt('snapshot')
      and dbt('run', '--select', '+fact_taxi_trips'))
check('Dựng kho tạm và build Fact', ok)
if not ok:
    sys.exit(1)
check('Ban đầu: A 2 dòng, B 1 dòng', fact_by_file() == {A: (2, 1), B: (1, 2)}, str(fact_by_file()))
check('#34 dbt test Fact (11 khóa ngoại + not_null) PASS', dbt('test', '--select', 'fact_taxi_trips',
                                                             '--exclude', 'path:tests/olap'))
rels = sum(1 for line in open(os.path.join(DBT_DIR, 'models', 'dds', 'facts', 'schema.yml'), encoding='utf-8')
           if 'relationships:' in line)
check('#34 YAML Fact khai báo đủ 11 khóa ngoại', rels == 11, f'relationships={rels}')

# ------------------------------------------------------------------ #4
load_raw_file(A, 3, [trip(A, 1, 3, valid=False), trip(A, 2, 3, valid=False)])
dbt('run', '--select', 'fact_taxi_trips')
check('#4 nạp lại A với 0 dòng hợp lệ: Fact không còn dòng nào của A',
      fact_by_file() == {B: (1, 2)}, str(fact_by_file()))
check('#4 khớp staging sau khi nạp lại tập rỗng', dbt('test', '--select', 'assert_fact_matches_staging'))

load_raw_file(A, 4, [trip(A, 1, 4)])
dbt('run', '--select', 'fact_taxi_trips')
check('#4 nạp lại A với 1 dòng: đúng 1 dòng batch 4', fact_by_file() == {A: (1, 4), B: (1, 2)},
      str(fact_by_file()))
before = sql('select count(*), sum(totalamount), sum(pickuplocationsk) from dds.facttaxitrip')
dbt('run', '--select', 'fact_taxi_trips')
check('#4 chạy lại lần nữa: số dòng, doanh thu, khóa không đổi',
      sql('select count(*), sum(totalamount), sum(pickuplocationsk) from dds.facttaxitrip') == before)

con = connect()
con.execute('delete from raw.yellow_tripdata where source_file_name = ?', [B])
con.close()
dbt('run', '--select', 'fact_taxi_trips')
check('#4 xóa B khỏi raw: Fact không còn B', fact_by_file() == {A: (1, 4)}, str(fact_by_file()))
check('#4 khớp staging sau khi xóa file', dbt('test', '--select', 'assert_fact_matches_staging'))

# ------------------------------------------------------------------ #34 đổi zone (SCD2)
con = connect()
con.execute("update raw.taxi_zone_lookup set zone = 'JFK Airport Terminal' where location_id = 132")
con.close()
ok = dbt('snapshot') and dbt('run', '--select', 'dim_location')
check('#34 snapshot + build DimLocation sau khi đổi zone', ok)
v = sql('select locationsk, versionno, zone, iscurrent, validfrom, validto from dds.dimlocation '
        'where locationid = 132 order by versionno')
check('#34 zone 132 có 2 phiên bản, SK 13201 và 13202', [r[0] for r in v] == [13201, 13202], str(v))
check('#34 phiên bản 1 đã đóng, giữ tên cũ', len(v) == 2 and v[0][2] == 'JFK Airport' and v[0][3] is False)
check('#34 phiên bản 2 hiện hành, tên mới, mở tới 9999-12-31',
      len(v) == 2 and v[1][2] == 'JFK Airport Terminal' and v[1][3] is True and v[1][5].year == 9999)
check('#34 phiên bản 1 đóng đúng lúc phiên bản 2 mở (không khe, không chồng)',
      len(v) == 2 and v[0][5] == v[1][4])
check('#34 assert_dim_location_scd2_valid PASS', dbt('test', '--select', 'assert_dim_location_scd2_valid'))

dbt('run', '--select', 'fact_taxi_trips')
check('#34 incremental: chuyến cũ giữ phiên bản 1 (13201)',
      sql('select distinct pickuplocationsk from dds.facttaxitrip') == [(13201,)])
dbt('run', '--select', 'fact_taxi_trips', '--full-refresh')
check('#34 full refresh: chuyến đón trước khi đổi vẫn tra ra 13201',
      sql('select distinct pickuplocationsk from dds.facttaxitrip') == [(13201,)])
# Cùng điều kiện nối như Fact: [validfrom, validto) tại thời điểm đón.
after = sql('select l.locationsk from dds.dimlocation l, (select max(validfrom) + interval 1 minute t '
            'from dds.dimlocation where locationid = 132) x '
            'where l.locationid = 132 and x.t >= l.validfrom and x.t < l.validto')
check('#34 thời điểm sau khi đổi tra ra phiên bản 2 (13202)', after == [(13202,)], str(after))

shutil.rmtree(WORK, ignore_errors=True)
failed = [n for n, ok in results if not ok]
print(f'=== {len(results) - len(failed)}/{len(results)} PASS' + (f' | FAIL: {failed}' if failed else ''))
sys.exit(1 if failed else 0)
