"""Cấu hình dạng bảng dùng chung giữa Mage, dbt và QA (#32, #35).

Hai file CSV nằm trong dbt/seeds/ là NGUỒN DUY NHẤT:
- analysis_period.csv          : kỳ phân tích (tháng đầu, tháng cuối). dbt nạp thành
                                 control.analysis_period; staging, dim_date đọc bảng đó.
- raw_trip_column_mapping.csv  : cột đích trong raw.yellow_tripdata -> tên cột trong file Parquet,
                                 kiểu dữ liệu, tháng bắt đầu bắt buộc có. dbt nạp thành
                                 control.raw_trip_column_mapping (để tra cứu, làm metadata).
Python (bộ nạp raw) đọc thẳng file CSV vì bước nạp chạy TRƯỚC dbt.

Đổi kỳ phân tích hoặc thêm cột nguồn: sửa CSV, không sửa code. Sau đó chạy
`dbt build --full-refresh` (xem HUONG_DAN_CHAY.md).
"""
import csv
import os
import re

SEEDS_DIR = os.environ.get('DBT_SEEDS_DIR', '/home/src/dbt/seeds')
PERIOD_FILE = 'analysis_period.csv'
MAPPING_FILE = 'raw_trip_column_mapping.csv'

ALLOWED_TYPES = {'INTEGER', 'BIGINT', 'DOUBLE', 'TIMESTAMP', 'VARCHAR'}
IDENTIFIER = re.compile(r'[A-Za-z_][A-Za-z0-9_]*')
MONTH_START = re.compile(r'(\d{4})-(0[1-9]|1[0-2])-01')


def _read(name):
    path = os.path.join(SEEDS_DIR, name)
    if not os.path.isfile(path):
        raise FileNotFoundError(f'Thiếu file cấu hình {path}')
    with open(path, encoding='utf-8-sig', newline='') as f:
        return path, list(csv.DictReader(f))


def _month(value, path, field):
    text = (value or '').strip()
    if not MONTH_START.fullmatch(text):
        raise ValueError(f'{path}: {field}={value!r} không hợp lệ, cần ngày đầu tháng YYYY-MM-01')
    return text[:7]


def analysis_period():
    """(tháng đầu, tháng cuối) dạng 'YYYY-MM', cả hai được tính."""
    path, rows = _read(PERIOD_FILE)
    if len(rows) != 1:
        raise ValueError(f'{path}: cần đúng 1 dòng cấu hình, đang có {len(rows)}')
    start = _month(rows[0].get('start_month'), path, 'start_month')
    end = _month(rows[0].get('end_month'), path, 'end_month')
    if start > end:
        raise ValueError(f'{path}: start_month {start} sau end_month {end}')
    return start, end


def raw_trip_mapping():
    """(target, optional).

    target  : {cột đích: (tên cột nguồn, kiểu)} theo thứ tự trong file.
    optional: {cột đích: tháng 'YYYY-MM' bắt đầu bắt buộc có}; file của tháng trước đó được thiếu cột
              này (nạp NULL).
    """
    path, rows = _read(MAPPING_FILE)
    target, optional, seen_source = {}, {}, set()
    for i, row in enumerate(rows, start=2):
        t = (row.get('target_column') or '').strip()
        s = (row.get('source_column') or '').strip()
        typ = (row.get('data_type') or '').strip().upper()
        if not IDENTIFIER.fullmatch(t) or not IDENTIFIER.fullmatch(s):
            raise ValueError(f'{path} dòng {i}: tên cột không hợp lệ ({t!r}, {s!r})')
        if typ not in ALLOWED_TYPES:
            raise ValueError(f'{path} dòng {i}: kiểu {typ!r} không thuộc {sorted(ALLOWED_TYPES)}')
        if t in target or s.lower() in seen_source:
            raise ValueError(f'{path} dòng {i}: cột {t!r} hoặc nguồn {s!r} bị khai báo hai lần')
        target[t] = (s, typ)
        seen_source.add(s.lower())
        if (row.get('required_from_month') or '').strip():
            optional[t] = _month(row['required_from_month'], path, f'required_from_month ({t})')
    if not target:
        raise ValueError(f'{path}: không có cột nào')
    return target, optional
