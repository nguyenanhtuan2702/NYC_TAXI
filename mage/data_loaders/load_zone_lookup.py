"""Đọc Taxi Zone Lookup (CSV) cho pipeline ingest_zone_lookup.

#26: mọi lỗi ở bước đọc đều có dòng log FAILED trong control.etl_control:
  - file rỗng hoàn toàn: trả bảng rỗng có header, exporter kiểm tra và ghi FAILED;
  - thiếu file, lỗi phân tích CSV (số cột lệch, dấu nháy hở), lỗi mã hóa...: loader ghi FAILED ngay tại
    đây (kèm tên file và lý do) rồi báo lỗi. Exporter không chạy nên raw.taxi_zone_lookup giữ nguyên.
"""
from datetime import datetime

import pandas as pd

if 'data_loader' not in globals():
    from mage_ai.data_preparation.decorators import data_loader

PIPELINE_NAME = 'ingest_zone_lookup'
SOURCE_FILE = 'taxi_zone_lookup.csv'
EXPECTED = ['location_id', 'borough', 'zone', 'service_zone']


def log_read_failure(path, error, started):
    """Ghi một dòng FAILED cho lỗi đọc CSV (transaction riêng, không đụng bảng dữ liệu)."""
    try:
        from mage.utils.duckdb_helpers import connect, init_schema, next_batch_id, write_log
    except ImportError:  # khi Mage đặt thư mục project làm gốc import
        from utils.duckdb_helpers import connect, init_schema, next_batch_id, write_log
    message = f'READ {SOURCE_FILE} ({path}): {type(error).__name__}: {error}'[:2000]
    con = connect()
    try:
        init_schema(con)
        write_log(con, PIPELINE_NAME, next_batch_id(con), SOURCE_FILE, started, 0, 0,
                  'FAILED', message, started)
    finally:
        con.close()
    return message


@data_loader
def load_zone_lookup(*args, **kwargs):
    started = datetime.now()
    path = kwargs.get('zone_csv_path') or f'/home/src/data/reference/{SOURCE_FILE}'
    try:
        # keep_default_na=False: giữ nguyên chữ 'N/A' trong file nguồn, không biến thành NULL.
        # dtype=str: kiểm kiểu ở bước exporter (ID không phải số -> FAILED có ghi log), không để pandas
        # tự đoán kiểu rồi lỗi ở đây.
        df = pd.read_csv(path, keep_default_na=False, dtype=str)
    except pd.errors.EmptyDataError:
        # File rỗng hoàn toàn (không cả header). Trả bảng rỗng để exporter ghi log FAILED có tên
        # file và lý do "không có dòng".
        df = pd.DataFrame(columns=['LocationID', 'Borough', 'Zone', 'service_zone'])
    except Exception as e:  # thiếu file, ParserError, UnicodeDecodeError, quyền đọc...
        message = log_read_failure(path, e, started)
        print(f'[FAILED] {SOURCE_FILE} | {message}')
        raise RuntimeError(message) from e
    df = df.rename(columns={
        'LocationID': 'location_id',
        'Borough': 'borough',
        'Zone': 'zone',
    })
    df['source_file_name'] = SOURCE_FILE
    return df
