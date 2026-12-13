"""Ghi Taxi Zone Lookup vào DuckDB: raw.taxi_zone_lookup (thay toàn bộ mỗi lần chạy).

#18: thay dữ liệu và ghi log SUCCESS trong cùng một transaction; lỗi thì rollback rồi mới ghi FAILED.
#26: kiểm tra CSV TRƯỚC khi đụng bảng: rỗng, thiếu cột, LocationID NULL/không phải số/trùng, borough
hoặc zone chỉ toàn khoảng trắng. Sai thì ghi log FAILED (kèm tên file và lý do) và giữ nguyên lookup
tốt gần nhất trong raw.taxi_zone_lookup. Mọi lỗi, kể cả lỗi trước khi kiểm tra, đều có dòng log.
"""
from datetime import datetime

import pandas as pd

try:
    from mage.utils.duckdb_helpers import connect, init_schema, next_batch_id, write_log
except ImportError:  # khi Mage đặt thư mục project làm gốc import
    from utils.duckdb_helpers import connect, init_schema, next_batch_id, write_log

if 'data_exporter' not in globals():
    from mage_ai.data_preparation.decorators import data_exporter

PIPELINE_NAME = 'ingest_zone_lookup'
TABLE = 'raw.taxi_zone_lookup'
SOURCE_FILE = 'taxi_zone_lookup.csv'
REQUIRED = ['location_id', 'borough', 'zone', 'service_zone']
COLUMNS = REQUIRED + ['source_file_name', 'batch_id']


def validate_zone_lookup(df):
    """Trả về (DataFrame đã chuẩn hóa kiểu, danh sách lỗi). Lỗi rỗng nghĩa là dữ liệu dùng được."""
    errors = []
    if df is None or len(df.columns) == 0:
        return None, ['không đọc được cột nào (file rỗng hoặc sai định dạng)']
    missing = [c for c in REQUIRED if c not in df.columns]
    if missing:
        return None, [f'thiếu cột {missing}; cột hiện có: {list(df.columns)}']
    if len(df) == 0:
        return None, ['file không có dòng dữ liệu nào']

    df = df.copy()
    for c in ['borough', 'zone', 'service_zone']:
        df[c] = df[c].fillna('').astype(str).str.strip()
    raw_id = df['location_id'].astype(str).str.strip()
    ids = pd.to_numeric(raw_id.where(raw_id != ''), errors='coerce')
    bad_id = ids.isna() | (ids % 1 != 0) | (ids <= 0)
    if bad_id.any():
        errors.append(f'{int(bad_id.sum())} dòng LocationID trống/không phải số nguyên dương: '
                      f'{raw_id[bad_id].head(5).tolist()}')
    dup = ids[~bad_id & ids.duplicated(keep=False)].unique()
    if len(dup):
        errors.append(f'LocationID trùng: {sorted(int(x) for x in dup)[:10]}')
    for c in ['borough', 'zone']:
        blank = df[c] == ''
        if blank.any():
            errors.append(f'{int(blank.sum())} dòng {c} trống hoặc chỉ có khoảng trắng '
                          f'(LocationID {raw_id[blank].head(5).tolist()})')
    if errors:
        return None, errors
    df['location_id'] = ids.astype('int64')
    return df, []


@data_exporter
def export_zone_lookup(df, **kwargs):
    started = datetime.now()
    file_name = SOURCE_FILE
    if df is not None and 'source_file_name' in df.columns and len(df):
        file_name = str(df['source_file_name'].iloc[0])
    con = connect()
    try:
        init_schema(con)
        batch_id = next_batch_id(con)
        rows_read = 0 if df is None else len(df)
        loaded, status, err = 0, 'SUCCESS', None

        clean, errors = validate_zone_lookup(df)
        if errors:
            status, err = 'FAILED', f'VALIDATION {file_name}: ' + '; '.join(errors)
        else:
            clean = clean.assign(source_file_name=file_name, batch_id=batch_id)[COLUMNS]
            try:
                con.register('zone_df', clean)
                con.begin()
                con.execute(f'DELETE FROM {TABLE}')
                loaded = con.execute(
                    f'INSERT INTO {TABLE} ({", ".join(COLUMNS)}) SELECT {", ".join(COLUMNS)} FROM zone_df'
                ).fetchone()[0]
                # #18: log SUCCESS cùng transaction với dữ liệu: cùng commit hoặc cùng rollback.
                write_log(con, PIPELINE_NAME, batch_id, file_name, started, rows_read, loaded,
                          status, err, started)
                con.commit()
            except Exception as e:
                status, err, loaded = 'FAILED', str(e)[:2000], 0
                try:
                    con.rollback()
                except Exception:
                    pass
            finally:
                con.unregister('zone_df')

        if status == 'FAILED':
            # FAILED ghi sau rollback (hoặc khi chưa đụng bảng), trong transaction riêng.
            # raw.taxi_zone_lookup giữ nguyên bản tốt gần nhất.
            write_log(con, PIPELINE_NAME, batch_id, file_name, started, rows_read, 0,
                      status, err[:2000], started)
        print(f'[{status}] {file_name} | đọc {rows_read:,} | nạp {loaded:,} | batch {batch_id} | {err or ""}')
        if status == 'FAILED':
            raise RuntimeError(err)
    finally:
        con.close()
