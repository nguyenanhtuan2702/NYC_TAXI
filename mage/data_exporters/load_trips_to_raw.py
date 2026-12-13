"""Nạp Yellow Taxi Trip Records (Parquet) vào DuckDB: raw.yellow_tripdata.

- Tự tải file còn thiếu từ nguồn TLC vào data/raw (retry, tải vào .tmp, đọc thử được rồi mới thay bản cũ).
- Tất cả hoặc không (#18): mỗi file nạp trong MỘT transaction gồm xóa dòng cũ của file, INSERT lại,
  ghi log SUCCESS vào control.etl_control và ghi phiên bản nguồn vào control.source_file_meta.
  Lỗi ở bất kỳ bước nào thì rollback cả bốn; log FAILED ghi riêng SAU rollback.
- LSET và danh sách file đã xong tính theo lượt nạp GẦN NHẤT của từng file (#24): file có lượt cuối
  FAILED được nạp lại dù trước đó từng SUCCESS.
- Schema drift: file thiếu cột bắt buộc thì FAILED (không nạp NULL âm thầm); cột lạ thì cảnh báo.
- Phát hiện TLC phát hành lại file (#24): so ETag/kích thước (HEAD) với control.source_file_meta, kết
  quả là CHANGED (tải lại, nạp lại), UNCHANGED hoặc UNVERIFIED (HEAD lỗi / không đủ bằng chứng: không
  nạp lại nhưng báo riêng trong tổng kết và ghi last_check_status, không coi là "nguồn không đổi").
  Bằng chứng phiên bản lưu ở cột evidence: DOWNLOAD (header của chính lượt tải), LOCAL_FILE (nạp từ
  file có sẵn, chỉ biết kích thước), HEAD_SIZE_MATCH (mốc ban đầu theo kích thước).
- Kiểm đầu vào (#25): tên file và biến tháng phải là tháng thật (01-12) trong kỳ phân tích
  PERIOD_START..PERIOD_END; khoảng ngược hoặc tập chọn rỗng thì báo lỗi thay vì "thành công với 0 file".

Biến pipeline: file_name (tên file hoặc ALL), year, start_month, end_month (YYYY-MM), use_lset,
check_source_updates (mặc định true), force_download (mặc định false: dùng file đã có trong data/raw).
"""
import os
import re
import shutil
import time
import urllib.error
import urllib.request
from datetime import datetime

try:
    from mage.utils.duckdb_helpers import connect, init_schema, next_batch_id, write_log
    from mage.utils.project_config import analysis_period, raw_trip_mapping
except ImportError:  # khi Mage đặt thư mục project làm gốc import
    from utils.duckdb_helpers import connect, init_schema, next_batch_id, write_log
    from utils.project_config import analysis_period, raw_trip_mapping

if 'data_exporter' not in globals():
    from mage_ai.data_preparation.decorators import data_exporter

RAW_DIR = os.environ.get('RAW_DATA_DIR', '/home/src/data/raw')
BASE_URL = 'https://d37ci6vzurychx.cloudfront.net/trip-data'
TABLE = 'raw.yellow_tripdata'
PIPELINE_NAME = 'ingest_yellow_trips'
# Kỳ phân tích (#32): đọc từ dbt/seeds/analysis_period.csv, cùng nguồn với Rule DQ02 ở staging và
# DimDate (dbt nạp file này thành control.analysis_period).
PERIOD_START, PERIOD_END = analysis_period()
FIRST_MONTH = PERIOD_START
MONTH_RE = r'(\d{4})-(0[1-9]|1[0-2])'
FILE_PATTERN = re.compile(rf'yellow_tripdata_{MONTH_RE}\.parquet')
MONTH_PATTERN = re.compile(MONTH_RE)

# Cột đích -> (tên cột trong Parquet, kiểu), so khớp không phân biệt hoa thường (vd Airport_fee), và
# cột được phép thiếu trước một tháng (cbd_congestion_fee chỉ có từ 2025-01): đọc từ
# dbt/seeds/raw_trip_column_mapping.csv (#35), không viết cố định trong code.
TARGET, OPTIONAL_COLUMNS = raw_trip_mapping()
AUDIT_COLUMNS = ['source_file_name', 'source_row_number', 'batch_id', 'load_datetime']

# Kết quả kiểm tra phiên bản nguồn của một file đã nạp.
CHANGED, UNCHANGED, UNVERIFIED = 'CHANGED', 'UNCHANGED', 'UNVERIFIED'


def to_bool(v, default=False):
    if v is None or str(v).strip() == '':
        return default
    return str(v).strip().lower() in ('1', 'true', 'yes', 'y')


# --------------------------------------------------------------------------- kiểm đầu vào (#25)
def period_months():
    """Mọi tháng 'YYYY-MM' trong kỳ phân tích, tăng dần."""
    y, m = map(int, PERIOD_START.split('-'))
    out = []
    while f'{y}-{m:02d}' <= PERIOD_END:
        out.append(f'{y}-{m:02d}')
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def file_month(file_name):
    """Tháng 'YYYY-MM' của một tên file; lỗi rõ ràng nếu tên sai, tháng không có thật hoặc ngoài kỳ."""
    match = FILE_PATTERN.fullmatch(str(file_name))
    if not match:
        raise ValueError(f'Tên file không hợp lệ: {file_name!r} (cần yellow_tripdata_YYYY-MM.parquet, '
                         f'tháng 01-12)')
    month = f'{match.group(1)}-{match.group(2)}'
    if not PERIOD_START <= month <= PERIOD_END:
        raise ValueError(f'{file_name}: tháng {month} ngoài kỳ phân tích {PERIOD_START}..{PERIOD_END}; '
                         f'dòng của file này sẽ bị loại khỏi Fact (Rule DQ02) nên không nạp')
    return month


def parse_month(value, name):
    """Biến start_month/end_month: đúng dạng YYYY-MM (tháng 01-12) và nằm trong kỳ phân tích."""
    text = str(value).strip()
    if not MONTH_PATTERN.fullmatch(text):
        raise ValueError(f'{name}={value!r} không hợp lệ: cần dạng YYYY-MM với tháng 01-12 (vd 2024-03)')
    if not PERIOD_START <= text <= PERIOD_END:
        raise ValueError(f'{name}={text} ngoài kỳ phân tích {PERIOD_START}..{PERIOD_END}')
    return text


def parse_year(value):
    years = sorted({m[:4] for m in period_months()})
    text = str(value).strip()
    if text not in years:
        raise ValueError(f'year={value!r} không hợp lệ: kỳ phân tích chỉ gồm năm {", ".join(years)}')
    return text


def select_months(year=None, start_month=None, end_month=None):
    """Danh sách tháng cần xét. Không bao giờ trả về rỗng: tập chọn rỗng là lỗi của tham số."""
    months = period_months()
    if year not in (None, ''):
        y = parse_year(year)
        months = [m for m in months if m.startswith(y)]
    start = parse_month(start_month, 'start_month') if start_month not in (None, '') else None
    end = parse_month(end_month, 'end_month') if end_month not in (None, '') else None
    if start and end and start > end:
        raise ValueError(f'Khoảng tháng ngược: start_month={start} > end_month={end}')
    if start:
        months = [m for m in months if m >= start]
    if end:
        months = [m for m in months if m <= end]
    if not months:
        raise ValueError(f'Không có tháng nào được chọn (year={year}, start_month={start_month}, '
                         f'end_month={end_month})')
    return months


# --------------------------------------------------------------------------- phiên bản nguồn (#24)
def remote_metadata(file_name, timeout=30):
    """HEAD file trên TLC. Trả về (meta, lỗi): meta None nếu HEAD lỗi hoặc không có ETag lẫn kích thước."""
    req = urllib.request.Request(f'{BASE_URL}/{file_name}', method='HEAD',
                                 headers={'User-Agent': 'Mozilla/5.0'})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            meta = headers_to_meta(resp.headers)
    except Exception as e:
        return None, f'HEAD lỗi: {e}'
    if not meta['etag'] and not meta['content_length']:
        return None, 'HEAD không trả ETag lẫn Content-Length'
    return meta, None


def headers_to_meta(headers):
    length = headers.get('Content-Length')
    return {'etag': (headers.get('ETag') or '').strip('"') or None,
            'content_length': int(length) if length else None,
            'last_modified': headers.get('Last-Modified')}


def save_metadata(con, file_name, meta, batch_id, evidence, local_size, check_status):
    """Ghi phiên bản nguồn. Không tự mở transaction: gọi bên trong transaction của bên gọi."""
    meta = meta or {'etag': None, 'content_length': None, 'last_modified': None}
    con.execute('DELETE FROM control.source_file_meta WHERE source_file_name = ?', [file_name])
    con.execute('INSERT INTO control.source_file_meta (source_file_name, etag, content_length, '
                'last_modified, batch_id, evidence, local_size, last_check_status, last_checked_at) '
                'VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
                [file_name, meta['etag'], meta['content_length'], meta['last_modified'], batch_id,
                 evidence, local_size, check_status, datetime.now()])


def record_check(con, file_name, status):
    con.execute('UPDATE control.source_file_meta SET last_check_status = ?, last_checked_at = ? '
                'WHERE source_file_name = ?', [status, datetime.now(), file_name])


def mark_pending_reload(con, file_name):
    """Ghi nhận nguồn đã đổi (CHANGED) nhưng bản mới chưa nạp xong.

    Dấu này chỉ bị xóa khi một lượt nạp từ bản TẢI MỚI thành công (save_metadata ghi đè UNCHANGED).
    Nhờ vậy nếu tải bản mới lỗi, lượt chạy sau vẫn phải tải lại, không nạp nhầm bản local cũ rồi báo
    SUCCESS (#24), kể cả khi lúc đó HEAD lỗi.
    """
    con.begin()
    if con.execute('SELECT count(*) FROM control.source_file_meta WHERE source_file_name = ?',
                   [file_name]).fetchone()[0]:
        record_check(con, file_name, CHANGED)
    else:
        con.execute('INSERT INTO control.source_file_meta (source_file_name, last_check_status, '
                    'last_checked_at) VALUES (?, ?, ?)', [file_name, CHANGED, datetime.now()])
    con.commit()


def pending_reload(con, file_name):
    """True nếu lần kiểm tra gần nhất thấy nguồn đã đổi mà bản mới chưa được nạp."""
    row = con.execute('SELECT last_check_status FROM control.source_file_meta WHERE source_file_name = ?',
                      [file_name]).fetchone()
    return bool(row) and row[0] == CHANGED


def source_changed(con, file_name):
    """(CHANGED | UNCHANGED | UNVERIFIED, lý do) cho một file có lượt nạp gần nhất SUCCESS.

    Có bản ghi trong control.source_file_meta: so ETag (nếu cả hai có), nếu không thì so kích thước
    (content_length đã ghi, hoặc local_size với bằng chứng LOCAL_FILE).
    Chưa có (file nạp trước khi có bảng này): so kích thước file local với Content-Length; khớp thì ghi
    mốc với bằng chứng HEAD_SIZE_MATCH. Không có file local để so thì UNVERIFIED.
    HEAD lỗi hoặc không đủ thông tin để so: UNVERIFIED, không bao giờ coi là UNCHANGED.
    """
    meta, err = remote_metadata(file_name)
    row = con.execute('SELECT etag, coalesce(content_length, local_size) FROM control.source_file_meta '
                      'WHERE source_file_name = ?', [file_name]).fetchone()
    if meta is None:
        if row:
            record_check(con, file_name, UNVERIFIED)
        return UNVERIFIED, err
    if row:
        etag, length = row
        if etag and meta['etag']:
            status, why = ((CHANGED, f'ETag đổi {etag} -> {meta["etag"]}') if etag != meta['etag']
                           else (UNCHANGED, 'ETag không đổi'))
        elif length and meta['content_length']:
            status, why = ((CHANGED, f'kích thước đổi {length:,} -> {meta["content_length"]:,} byte')
                           if length != meta['content_length']
                           else (UNCHANGED, 'kích thước không đổi (chưa có ETag để so)'))
        else:
            status, why = UNVERIFIED, 'không có ETag/kích thước chung để so'
        record_check(con, file_name, status)
        return status, why
    local = os.path.join(RAW_DIR, file_name)
    if not os.path.exists(local):
        return UNVERIFIED, 'chưa có mốc phiên bản và không có file local để so (chạy force_download=true)'
    size = os.path.getsize(local)
    if not meta['content_length']:
        return UNVERIFIED, 'chưa có mốc phiên bản và HEAD không có Content-Length'
    if size != meta['content_length']:
        return CHANGED, f'file local {size:,} byte khác nguồn {meta["content_length"]:,} byte'
    con.begin()
    save_metadata(con, file_name, meta, None, 'HEAD_SIZE_MATCH', size, UNCHANGED)
    con.commit()
    return UNCHANGED, 'ghi mốc phiên bản nguồn (theo kích thước)'


# --------------------------------------------------------------------------- tải file
def download_to_tmp(file_name, max_retries=3):
    """Tải vào <file>.tmp, không đụng bản local cũ. Trả về (đường dẫn tmp, meta, lỗi).

    meta lấy từ header của chính lượt GET nên đúng phiên bản đã tải (không phải một lần HEAD khác).
    """
    os.makedirs(RAW_DIR, exist_ok=True)
    tmp = os.path.join(RAW_DIR, file_name + '.tmp')
    url = f'{BASE_URL}/{file_name}'
    last = None
    for attempt in range(1, max_retries + 1):
        print(f'[DOWNLOAD] {file_name} (lần {attempt}/{max_retries})...')
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
            with urllib.request.urlopen(req, timeout=120) as resp, open(tmp, 'wb') as out:
                meta = headers_to_meta(resp.headers)
                shutil.copyfileobj(resp, out)
            size = os.path.getsize(tmp)
            if meta['content_length'] and size != meta['content_length']:
                raise IOError(f'tải thiếu: {size:,}/{meta["content_length"]:,} byte')
            print(f'[DOWNLOAD OK] {file_name} ({size:,} byte)')
            return tmp, meta, None
        except urllib.error.HTTPError as e:
            last = f'HTTP {e.code}: {e.reason}'
            if e.code in (403, 404):
                remove_quietly(tmp)
                print(f'[DOWNLOAD] {file_name}: nguồn chưa có ({last})')
                return None, None, last
        except Exception as e:
            last = str(e)
        remove_quietly(tmp)
        print(f'[DOWNLOAD WARN] {file_name}: {last}')
        if attempt < max_retries:
            time.sleep(3 * (2 ** (attempt - 1)))
    return None, None, f'Tải thất bại sau {max_retries} lần: {last}'


def remove_quietly(path):
    try:
        if path and os.path.exists(path):
            os.remove(path)
    except OSError:
        pass


def build_insert_sql(con, path, month):
    """SELECT khớp cột theo tên (không phân biệt hoa thường).

    Thiếu cột bắt buộc thì lỗi: nếu nạp NULL, Fact sẽ COALESCE thành 0 (vd tiền boa = 0) mà không
    ai biết. Chỉ cột trong OPTIONAL_COLUMNS được thiếu ở các tháng trước tháng bắt buộc (thành NULL).
    month: tháng 'YYYY-MM' của file (truyền vào vì có thể đang đọc file .tmp).
    """
    source_cols = {r[0].lower(): r[0] for r in
                   con.execute('SELECT column_name FROM (DESCRIBE SELECT * FROM read_parquet(?))',
                               [path]).fetchall()}
    missing = [t for t, (src, _) in TARGET.items()
               if src.lower() not in source_cols
               and not (t in OPTIONAL_COLUMNS and month < OPTIONAL_COLUMNS[t])]
    if missing:
        raise ValueError(f'Schema drift: file thiếu cột bắt buộc {missing}; '
                         f'cột hiện có: {sorted(source_cols.values())}')
    extra = sorted(set(source_cols) - {src.lower() for src, _ in TARGET.values()})
    if extra:
        print(f'[SCHEMA WARN] {os.path.basename(path)}: cột mới chưa được nạp {extra}')
    select = []
    for target, (source, sql_type) in TARGET.items():
        actual = source_cols.get(source.lower())
        expr = f'CAST("{actual}" AS {sql_type})' if actual else f'CAST(NULL AS {sql_type})'
        select.append(f'{expr} AS {target}')
    cols = ', '.join(list(TARGET) + ['source_file_name', 'source_row_number', 'batch_id'])
    return (f'INSERT INTO {TABLE} ({cols}) '
            f'SELECT {", ".join(select)}, ? AS source_file_name, '
            f'file_row_number + 1 AS source_row_number, ? AS batch_id '
            f'FROM read_parquet(?, file_row_number = true)')


def check_mapping_matches_table(con):
    """Mapping (#35) phải khớp đúng các cột nghiệp vụ của raw.yellow_tripdata (DDL), cả tên lẫn kiểu.

    Sửa mapping mà quên sửa DDL (hoặc ngược lại) thì dừng trước khi nạp, thay vì INSERT lỗi giữa chừng.
    """
    table = {name: typ.upper() for name, typ in con.execute(
        "SELECT column_name, data_type FROM information_schema.columns "
        "WHERE table_schema = 'raw' AND table_name = 'yellow_tripdata'").fetchall()}
    business = {c: t for c, t in table.items() if c not in AUDIT_COLUMNS}
    mapped = {c: t for c, (_, t) in TARGET.items()}
    problems = []
    if set(mapped) - set(business):
        problems.append(f'mapping có cột không có trong bảng: {sorted(set(mapped) - set(business))}')
    if set(business) - set(mapped):
        problems.append(f'bảng có cột chưa được mapping: {sorted(set(business) - set(mapped))}')
    wrong = {c: (mapped[c], business[c]) for c in set(mapped) & set(business) if mapped[c] != business[c]}
    if wrong:
        problems.append(f'kiểu khác nhau (mapping, bảng): {wrong}')
    if problems:
        raise ValueError('raw_trip_column_mapping.csv không khớp raw.yellow_tripdata (sql/ddl/02_create_raw.sql): '
                         + '; '.join(problems))


# --------------------------------------------------------------------------- nạp một file (#18)
def load_one(con, file_name, cet=None, force_download=False):
    month = file_month(file_name)
    started = datetime.now()
    cet = cet or started
    batch_id = next_batch_id(con)

    local = os.path.join(RAW_DIR, file_name)
    tmp, meta, evidence = None, None, 'LOCAL_FILE'
    if not force_download and os.path.exists(local) and pending_reload(con, file_name):
        # Lượt trước thấy nguồn đã đổi nhưng tải bản mới lỗi: bản local là bản CŨ, không được nạp lại.
        print(f'[PENDING RELOAD] {file_name}: nguồn đã đổi, bản mới chưa nạp -> bắt buộc tải lại')
        force_download = True
    if force_download or not os.path.exists(local):
        if force_download and os.path.exists(local):
            print(f'[DOWNLOAD] tải lại {file_name} (giữ bản local cũ tới khi bản mới nạp xong)')
        tmp, meta, reason = download_to_tmp(file_name)
        if tmp is None:
            write_log(con, PIPELINE_NAME, batch_id, file_name, cet, None, 0, 'FAILED',
                      f'DOWNLOAD: {reason}', started)
            raise RuntimeError(f'{file_name}: {reason}')
        evidence = 'DOWNLOAD'
    path = tmp or local

    rows_read, loaded, err = None, 0, None
    try:
        # Đọc thử trước khi đụng raw: file hỏng/tải dở thì lỗi ngay, bản local cũ vẫn còn.
        rows_read = con.execute('SELECT count(*) FROM read_parquet(?)', [path]).fetchone()[0]
        insert_sql = build_insert_sql(con, path, month)
        local_size = os.path.getsize(path)
        con.begin()
        con.execute(f'DELETE FROM {TABLE} WHERE source_file_name = ?', [file_name])
        loaded = con.execute(insert_sql, [file_name, batch_id, path]).fetchone()[0]
        if loaded != rows_read:
            raise RuntimeError(f'Số dòng nạp {loaded:,} khác số dòng đọc {rows_read:,}')
        # Log SUCCESS và phiên bản nguồn nằm CÙNG transaction với dữ liệu: cùng commit hoặc cùng rollback.
        write_log(con, PIPELINE_NAME, batch_id, file_name, cet, rows_read, loaded, 'SUCCESS', None, started)
        save_metadata(con, file_name, meta, batch_id, evidence, local_size, UNCHANGED)
        con.commit()
    except Exception as e:
        err, loaded = str(e)[:2000], 0
        try:
            con.rollback()
        except Exception:
            pass
        remove_quietly(tmp)
        # FAILED ghi sau rollback, trong transaction riêng (tự commit).
        write_log(con, PIPELINE_NAME, batch_id, file_name, cet, rows_read, 0, 'FAILED', err, started)
        read_txt = f'{rows_read:,}' if rows_read is not None else '?'
        print(f'[FAILED] {file_name} | đọc {read_txt} | nạp 0 | batch {batch_id} | {err}')
        raise RuntimeError(err) from e

    if tmp:
        # Dữ liệu đã commit từ bản mới: giờ mới thay bản local cũ.
        try:
            os.replace(tmp, local)
        except OSError as e:
            print(f'[WARN] {file_name}: đã nạp nhưng chưa thay được file local ({e}); '
                  f'bản mới vẫn ở {tmp}')
    print(f'[SUCCESS] {file_name} | đọc {rows_read:,} | nạp {loaded:,} | batch {batch_id} | {evidence}')


def latest_attempts(con):
    """{file: (status, rows_read, rows_loaded)} của lượt nạp GẦN NHẤT mỗi file (#24)."""
    rows = con.execute(
        'SELECT source_file_name, status, rows_read, rows_loaded FROM control.etl_control '
        'WHERE pipeline_name = ? '
        'QUALIFY row_number() OVER (PARTITION BY source_file_name ORDER BY control_id DESC) = 1',
        [PIPELINE_NAME]).fetchall()
    return {r[0]: r[1:] for r in rows}


def get_lset_month(con):
    """LSET = tháng cuối của dãy tháng liên tục có lượt nạp GẦN NHẤT là SUCCESS đủ dòng.

    Trả về (LSET, tập file đã xong). File SUCCESS rồi FAILED ở lượt sau không còn được tính là xong.
    """
    done = {f for f, (status, read, loaded) in latest_attempts(con).items()
            if status == 'SUCCESS' and read == loaded}
    # Nếu tiến trình dừng sau khi ghi CHANGED, log cuối vẫn có thể là SUCCESS của bản cũ.
    # Loại file khỏi cả tập được bỏ qua và mốc LSET để load_one tải bản đang chờ.
    pending = con.execute('SELECT source_file_name FROM control.source_file_meta '
                          'WHERE last_check_status = ?', [CHANGED]).fetchall()
    done.difference_update(row[0] for row in pending)
    last = None
    for m in period_months():
        if f'yellow_tripdata_{m}.parquet' not in done:
            break
        last = m
    return last, done


@data_exporter
def load_trips_to_raw(*args, **kwargs):
    file_name = kwargs.get('file_name')
    year = kwargs.get('year')
    start_month = kwargs.get('start_month')
    end_month = kwargs.get('end_month')
    use_lset = to_bool(kwargs.get('use_lset'), False)
    check_updates = to_bool(kwargs.get('check_source_updates'), True)
    force_download = to_bool(kwargs.get('force_download'), False)
    cet = datetime.now()

    # Kiểm tham số trước khi mở DuckDB: tham số sai thì dừng ngay với lỗi rõ ràng.
    if file_name and file_name != 'ALL':
        file_month(file_name)
    else:
        select_months(year, start_month, end_month)

    con = connect()
    try:
        init_schema(con)
        check_mapping_matches_table(con)

        if file_name and file_name != 'ALL':
            load_one(con, file_name, cet=cet, force_download=force_download)
            return

        lset_month, done = get_lset_month(con)
        print(f'[ETL CONTROL] LSET (tháng dữ liệu liên tục cuối) = {lset_month} | CET = {cet}')
        if use_lset and not (start_month or year) and lset_month:
            start_month = lset_month  # file cuối đã SUCCESS sẽ bị bỏ qua; tháng sau được nạp
        months = select_months(year, start_month, end_month)

        files = [f'yellow_tripdata_{m}.parquet' for m in months]
        print(f'Số file cần kiểm tra: {len(files)} ({months[0]}..{months[-1]})')

        failed, unverified = [], []
        for f in files:
            reload_file = force_download
            if f in done and not force_download:
                status, why = source_changed(con, f) if check_updates else (UNCHANGED, 'không kiểm tra')
                if status == UNVERIFIED:
                    print(f'[UNVERIFIED] {f}: {why} -> giữ bản đã nạp, chưa xác minh được nguồn')
                    unverified.append(f)
                    continue
                if status == UNCHANGED:
                    print(f'[SKIP] đã SUCCESS: {f} ({why})')
                    continue
                print(f'[SOURCE UPDATED] {f}: {why} -> tải lại và nạp lại')
                mark_pending_reload(con, f)
                reload_file = True
            try:
                load_one(con, f, cet=cet, force_download=reload_file)
            except Exception as e:
                print(f'[FILE FAILED] {f}: {e}')
                failed.append(f)

        print(f'=== TỔNG KẾT: {len(files)} file | lỗi: {len(failed)} {failed} | '
              f'chưa xác minh nguồn: {len(unverified)} {unverified}')
        if failed:
            raise RuntimeError(f'Còn {len(failed)} file chưa nạp được: {failed}')
    finally:
        con.close()
