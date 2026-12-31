#!/usr/bin/env python3
"""Runner QA chỉ đọc cho kho dữ liệu NYC Taxi trên DuckDB.

Chạy trong container Mage (có sẵn thư viện duckdb, cùng phiên bản với file dữ liệu):
  docker compose exec -T mage python /home/src/tests/run_quality_tests.py --suite smoke
hoặc từ máy host:
  .\\tasks.ps1 qa [preflight|smoke|deep|all|full]

Các suite:
  static     chỉ kiểm tra file trong repo (không mở database)
  preflight  static + mở database ở chế độ read_only
  smoke      preflight + mỗi bảng/view tồn tại, đọc được, có dữ liệu
  deep       smoke + kiểm tra hợp đồng schema, đối chiếu số dòng, khóa, SCD2, mart
  all        như deep
Thêm --include-large-scans để chạy các kiểm tra quét toàn bộ staging/Fact (vài chục giây).

Runner KHÔNG chạy ETL, DDL hay DML: database mở bằng duckdb.connect(read_only=True),
mọi lệnh ghi sẽ bị DuckDB từ chối. Kết quả lưu ở docs/test_plans_and_logs/runs/.

Kiểm tra bắt buộc: mọi kiểm tra đều bắt buộc, trừ các mã trong OPTIONAL_TESTS. Kiểm tra bắt buộc
bị BLOCKED nghĩa là chưa chứng minh được dữ liệu đúng, nên bị xử lý như lỗi (pipeline dừng,
không xuất dữ liệu cho Power BI). Kiểm tra không bắt buộc bị BLOCKED chỉ là cảnh báo.
Mã thoát: 0 = không có FAIL/BLOCKED, 1 = có FAIL, 2 = chỉ có BLOCKED ở kiểm tra không bắt buộc,
3 = có kiểm tra bắt buộc bị BLOCKED (không có FAIL).
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import os
import subprocess
import time
from datetime import date, datetime, timezone
from pathlib import Path
from shutil import which
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "docs" / "test_plans_and_logs" / "runs"
DEFAULT_DB = ROOT / "data" / "warehouse" / "nyc_taxi.duckdb"
STATUSES = ["PASS", "FAIL", "BLOCKED", "NOT RUN", "NOT APPLICABLE"]

# Kiểm tra KHÔNG bắt buộc (mã -> lý do). Mọi mã khác đều bắt buộc, kể cả kiểm tra thêm sau này:
# muốn một kiểm tra mới không chặn pipeline thì phải khai báo ở đây kèm lý do.
OPTIONAL_TESTS = {
    "PF-COMPOSE-01": "Chỉ kiểm tra cú pháp docker-compose.yml trên máy host; không liên quan đến dữ liệu",
}

EXIT_OK, EXIT_FAIL, EXIT_BLOCKED_OPTIONAL, EXIT_BLOCKED_MANDATORY = 0, 1, 2, 3


def is_mandatory(test_id: str) -> bool:
    return test_id not in OPTIONAL_TESTS

REQUIRED_FILES = [
    "docker-compose.yml",
    "Dockerfile",
    "requirements.txt",
    "requirements-dbt.txt",
    "mage/io_config.yaml",
    "mage/utils/duckdb_helpers.py",
    "mage/data_exporters/load_trips_to_raw.py",
    "mage/data_loaders/load_zone_lookup.py",
    "mage/data_exporters/export_zone_lookup.py",
    "sql/ddl/01_init_schemas.sql",
    "sql/ddl/02_create_raw.sql",
    "dbt/dbt_project.yml",
    "dbt/profiles.yml",
    "dbt/models/sources.yml",
    "dbt/models/staging/stg_yellow_taxi_trips.sql",
    "dbt/models/staging/stg_taxi_zone_lookup.sql",
    "dbt/snapshots/snap_taxi_zone_lookup.yml",
    "dbt/models/dds/facts/fact_taxi_trips.sql",
    "data/reference/taxi_zone_lookup.csv",
    "dbt/seeds/analysis_period.csv",
    "dbt/seeds/raw_trip_column_mapping.csv",
]

# Cấu hình dùng chung (#32, #35): đọc thẳng file CSV trong dbt/seeds (cùng nguồn với Mage và dbt).
PERIOD_FILE = ROOT / "dbt" / "seeds" / "analysis_period.csv"
MAPPING_FILE = ROOT / "dbt" / "seeds" / "raw_trip_column_mapping.csv"
MONTH_START = re.compile(r"(\d{4})-(0[1-9]|1[0-2])-01")


def add_months(d: date, n: int) -> date:
    y, m = divmod(d.month - 1 + n, 12)
    return date(d.year + y, m + 1, 1)


def analysis_period() -> tuple[date, date]:
    """(ngày đầu kỳ, ngày đầu tháng NGAY SAU tháng cuối) đọc từ analysis_period.csv; lỗi nếu file sai."""
    with PERIOD_FILE.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    if len(rows) != 1:
        raise ValueError(f"{PERIOD_FILE.name}: cần đúng 1 dòng, đang có {len(rows)}")
    values = []
    for field in ("start_month", "end_month"):
        text = (rows[0].get(field) or "").strip()
        if not MONTH_START.fullmatch(text):
            raise ValueError(f"{PERIOD_FILE.name}: {field}={text!r} phải là ngày đầu tháng YYYY-MM-01")
        values.append(date.fromisoformat(text))
    start, end_month = values
    if start > end_month:
        raise ValueError(f"{PERIOD_FILE.name}: start_month sau end_month")
    return start, add_months(end_month, 1)


def dimdate_expected_rows() -> int | None:
    """Số dòng DimDate: mỗi ngày từ đầu kỳ tới hết tháng sau tháng cuối, cộng dòng Unknown."""
    try:
        start, end = analysis_period()
    except Exception:
        return None  # PF-CFG-01 báo lỗi cấu hình
    return (add_months(end, 1) - start).days + 1

# Hợp đồng schema tầng raw (theo sql/ddl/02_create_raw.sql, kiểu DuckDB).
RAW_CONTRACT = {
    "raw.yellow_tripdata": {
        "vendor_id": "INTEGER", "tpep_pickup_datetime": "TIMESTAMP", "tpep_dropoff_datetime": "TIMESTAMP",
        "passenger_count": "BIGINT", "trip_distance": "DOUBLE", "ratecode_id": "BIGINT",
        "store_and_fwd_flag": "VARCHAR", "pu_location_id": "INTEGER", "do_location_id": "INTEGER",
        "payment_type": "BIGINT", "fare_amount": "DOUBLE", "extra": "DOUBLE", "mta_tax": "DOUBLE",
        "tip_amount": "DOUBLE", "tolls_amount": "DOUBLE", "improvement_surcharge": "DOUBLE",
        "total_amount": "DOUBLE", "congestion_surcharge": "DOUBLE", "airport_fee": "DOUBLE",
        "cbd_congestion_fee": "DOUBLE", "source_file_name": "VARCHAR", "source_row_number": "BIGINT",
        "batch_id": "BIGINT", "load_datetime": "TIMESTAMP",
    },
    "raw.taxi_zone_lookup": {
        "location_id": "INTEGER", "borough": "VARCHAR", "zone": "VARCHAR", "service_zone": "VARCHAR",
        "source_file_name": "VARCHAR", "batch_id": "BIGINT", "load_datetime": "TIMESTAMP",
    },
}
# Cột kiểm toán bắt buộc NOT NULL theo DDL.
RAW_NOT_NULL = [("raw.yellow_tripdata", "source_file_name"), ("raw.yellow_tripdata", "load_datetime"),
                ("raw.taxi_zone_lookup", "source_file_name"), ("raw.taxi_zone_lookup", "load_datetime")]

RELATIONS = {
    "raw": ["raw.yellow_tripdata", "raw.taxi_zone_lookup", "control.etl_control"],
    "stage": ["stage.stg_yellow_taxi_trips", "stage.stg_taxi_zone_lookup"],
    "snapshot": ["snapshots.snap_taxi_zone_lookup"],
    "fact": ["dds.facttaxitrip"],
    "olap": ["olap.mart_trips_daily", "olap.mart_hourly_activity", "olap.mart_routes_monthly",
             "olap.mart_trip_profile", "olap.mart_monthly_kpi"],
}

DIMENSIONS = [
    {"name": "DimDate", "table": "dds.dimdate", "sk": "datesk", "natural": ["fulldate"],
     "cols": ["datesk", "fulldate", "day", "dayofweek", "dayname", "weekofyear", "month", "monthname", "quarter", "year"],
     "expected_count": dimdate_expected_rows()},  # theo analysis_period.csv: 2024-01-01 .. 2026-01-31 + Unknown = 763
    {"name": "DimTime", "table": "dds.dimtime", "sk": "timesk", "natural": ["hour", "minute"],
     "cols": ["timesk", "hour", "minute", "timeofday", "timeslot"], "expected_count": 1441},
    {"name": "DimLocation", "table": "dds.dimlocation", "sk": "locationsk", "natural": ["locationid", "versionno"],
     "cols": ["locationsk", "locationid", "borough", "zone", "servicezone", "versionno", "validfrom", "validto", "iscurrent", "isonmap"],
     "expected_count": None},
    {"name": "DimVendor", "table": "dds.dimvendor", "sk": "vendorsk", "natural": ["vendorid"],
     "cols": ["vendorsk", "vendorid", "vendorname"], "expected_count": None},
    {"name": "DimPaymentType", "table": "dds.dimpaymenttype", "sk": "paymenttypesk", "natural": ["paymenttypeid"],
     "cols": ["paymenttypesk", "paymenttypeid", "paymenttypename"], "expected_count": None},
    {"name": "DimRateCode", "table": "dds.dimratecode", "sk": "ratecodesk", "natural": ["ratecodeid"],
     "cols": ["ratecodesk", "ratecodeid", "ratecodename"], "expected_count": None},
    {"name": "DimPassengerGroup", "table": "dds.dimpassengergroup", "sk": "passengergroupsk", "natural": ["passengergroupcode"],
     "cols": ["passengergroupsk", "passengergroupcode", "passengergroupname", "minpassengers", "maxpassengers"],
     "expected_count": 5},  # Unknown, NONE, SINGLE, SMALL, LARGE
    {"name": "DimDistanceGroup", "table": "dds.dimdistancegroup", "sk": "distancegroupsk", "natural": ["distancegroupcode"],
     "cols": ["distancegroupsk", "distancegroupcode", "distancegroupname", "mindistance", "maxdistance"],
     "expected_count": 4},
]

# Khóa ngoại của Fact -> (bảng Dimension, cột SK).
FACT_KEYS = {
    "pickupdatesk": ("dds.dimdate", "datesk"), "dropoffdatesk": ("dds.dimdate", "datesk"),
    "pickuptimesk": ("dds.dimtime", "timesk"), "dropofftimesk": ("dds.dimtime", "timesk"),
    "pickuplocationsk": ("dds.dimlocation", "locationsk"), "dropofflocationsk": ("dds.dimlocation", "locationsk"),
    "vendorsk": ("dds.dimvendor", "vendorsk"), "paymenttypesk": ("dds.dimpaymenttype", "paymenttypesk"),
    "ratecodesk": ("dds.dimratecode", "ratecodesk"), "passengergroupsk": ("dds.dimpassengergroup", "passengergroupsk"),
    "distancegroupsk": ("dds.dimdistancegroup", "distancegroupsk"),
}

# Hợp đồng cột của OLAP mart: các cột Power BI dùng (template .pbit, powerbi/dax/measures.dax).
# Mart được phép có thêm cột; thiếu hoặc đổi tên một cột trong danh sách thì trang dashboard lỗi khi refresh.
OLAP_MEASURES = [
    "total_trips", "total_passengers", "valid_passenger_trips", "total_distance", "valid_distance_trips",
    "total_duration_minutes", "valid_duration_trips", "valid_speed_trips", "sum_trip_speed",
    "valid_tip_rate_trips", "sum_trip_tip_rate", "credit_tip_amount", "credit_fare_amount",
    "fare_amount", "extra", "mta_tax", "tip_amount", "tolls_amount", "improvement_surcharge",
    "congestion_surcharge", "airport_fee", "cbd_congestion_fee", "total_revenue",
]
MART_CONTRACT = {
    "olap.mart_trips_daily": [
        "datesk", "fulldate", "year", "quarter", "month", "monthname", "weekofyear", "day", "dayofweek",
        "dayname", "locationsk", "locationid", "borough", "zone", "servicezone", "vendorsk", "vendorname",
        "paymenttypesk", "paymenttypename", "ratecodesk", "ratecodename", *OLAP_MEASURES],
    # #6: zone và hãng xe để lọc trang Revenue by Zone & Vendor theo ngày/giờ.
    "olap.mart_hourly_activity": [
        "activity_role", "datesk", "fulldate", "year", "month", "monthname", "dayofweek", "dayname",
        "hour", "timeofday", "timeslot", "locationsk", "locationid", "borough", "zone", "vendorsk",
        "vendorname", "total_trips", "total_passengers", "total_revenue"],
    "olap.mart_routes_monthly": [
        "year", "month", "pickup_locationsk", "pickup_locationid", "pickup_borough", "pickup_zone",
        "dropoff_locationsk", "dropoff_locationid", "dropoff_borough", "dropoff_zone", *OLAP_MEASURES],
    # #12: pickup_borough cho slicer quận; #7: valid_speed_distance/hours cho vận tốc tổng thể B1.
    "olap.mart_trip_profile": [
        "year", "month", "pickup_borough", "passengergroupsk", "passengergroupcode", "passengergroupname",
        "ratecodesk", "ratecodename", "distancegroupsk", "distancegroupcode", "distancegroupname",
        "paymenttypesk", "paymenttypename", *OLAP_MEASURES, "valid_speed_distance", "valid_speed_hours"],
    "olap.mart_monthly_kpi": [
        "month_start", "year", "month", "monthname", *OLAP_MEASURES, "avg_revenue_per_trip",
        "avg_fare_per_trip", "avg_surcharges_per_trip", "avg_tip_per_trip", "avg_distance_per_trip",
        "avg_duration_minutes", "avg_passengers_per_trip", "avg_speed_mph", "avg_tip_rate",
        "prev_month_trips", "prev_month_revenue", "trip_growth_mom", "revenue_growth_mom",
        "same_month_ly_trips", "same_month_ly_revenue", "trip_growth_yoy", "revenue_growth_yoy"],
}

SCOPES = ["raw", "stage", "dimension", "fact", "olap"]

# Tầng mà cổng deep của mỗi tầng cần smoke đạt trước (khớp với gates trong main). Khi chạy --scope một
# tầng, smoke của các tầng này cũng phải chạy, nếu không cổng luôn báo BLOCKED.
GATE_DEPENDENCIES = {"stage": ["raw"], "fact": ["stage", "dimension"], "olap": ["fact"]}


# --------------------------------------------------------------------------- báo cáo
class Reporter:
    def __init__(self, suite: str, scope: str, include_large_scans: bool):
        self.suite = suite
        self.scope = scope
        self.include_large_scans = include_large_scans
        self.started = datetime.now(timezone.utc)
        self.run_id = self.started.strftime("%Y%m%dT%H%M%SZ")
        self.tests: list[dict[str, Any]] = []

    def add(self, test_id: str, name: str, layer: str, status: str, expected: str,
            actual: Any = None, note: str = "", duration_ms: int | None = None) -> None:
        assert status in STATUSES, status
        self.tests.append({"test_id": test_id, "name": name, "layer": layer, "status": status,
                           "mandatory": is_mandatory(test_id), "expected": expected, "actual": actual,
                           "note": note, "duration_ms": duration_ms})

    def counts(self) -> dict[str, int]:
        return {key: sum(1 for t in self.tests if t["status"] == key) for key in STATUSES}

    def blocked(self, mandatory: bool) -> list[dict[str, Any]]:
        return [t for t in self.tests if t["status"] == "BLOCKED" and t["mandatory"] == mandatory]

    def overall(self) -> str:
        c = self.counts()
        if c["FAIL"]:
            return "FAIL"
        if self.blocked(mandatory=True):
            return "BLOCKED"
        if self.blocked(mandatory=False):
            return "WARN"
        if c["NOT RUN"]:
            return "PARTIAL"
        return "PASS"

    def exit_code(self) -> int:
        if self.counts()["FAIL"]:
            return EXIT_FAIL
        if self.blocked(mandatory=True):
            return EXIT_BLOCKED_MANDATORY
        if self.blocked(mandatory=False):
            return EXIT_BLOCKED_OPTIONAL
        return EXIT_OK

    def save(self) -> tuple[Path, Path]:
        RESULTS.mkdir(parents=True, exist_ok=True)
        json_path = RESULTS / f"run_{self.run_id}.json"
        md_path = RESULTS / f"run_{self.run_id}.md"
        finished = datetime.now(timezone.utc)
        payload = {
            "run_id": self.run_id, "started_at_utc": self.started.isoformat(),
            "finished_at_utc": finished.isoformat(), "engine": "duckdb", "suite": self.suite,
            "scope": self.scope, "read_only": True, "large_table_scans_enabled": self.include_large_scans,
            "overall_status": self.overall(), "exit_code": self.exit_code(), "counts": self.counts(),
            "blocked_mandatory": [t["test_id"] for t in self.blocked(mandatory=True)],
            "optional_tests": OPTIONAL_TESTS, "tests": self.tests,
        }
        json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")
        c = self.counts()
        lines = [
            f"# Lượt kiểm thử QA {self.run_id}", "",
            f"- Suite: `{self.suite}`", f"- Phạm vi: `{self.scope}`", "- Engine: DuckDB (read_only)",
            f"- Kết quả chung: **{self.overall()}**",
            f"- Quét toàn bảng lớn: **{'bật' if self.include_large_scans else 'tắt'}**", "",
            "## Tổng hợp", "",
            "| " + " | ".join(STATUSES) + " |", "|" + "---:|" * len(STATUSES),
            "| " + " | ".join(str(c[s]) for s in STATUSES) + " |", "",
            f"- BLOCKED ở kiểm tra bắt buộc: **{len(self.blocked(mandatory=True))}**"
            f" (chặn xuất dữ liệu); không bắt buộc: {len(self.blocked(mandatory=False))} (chỉ cảnh báo)",
            "- Kiểm tra không bắt buộc: " + "; ".join(f"`{k}` ({v})" for k, v in OPTIONAL_TESTS.items()), "",
            "## Kết quả", "",
            "| Mã | Tầng | Bắt buộc | Trạng thái | Kiểm tra | Kỳ vọng | Thực tế / ghi chú | ms |",
            "|---|---|:---:|---|---|---|---|---:|",
        ]
        for t in self.tests:
            detail = " ".join(str(x) for x in [t["actual"], t["note"]] if x not in (None, ""))
            detail = detail.replace("|", "\\|").replace("\n", " ")
            expected = str(t["expected"]).replace("|", "\\|").replace("\n", " ")
            ms = "" if t["duration_ms"] is None else str(t["duration_ms"])
            mandatory = "✔" if t["mandatory"] else ""
            lines.append(f"| {t['test_id']} | {t['layer']} | {mandatory} | **{t['status']}** | {t['name']} "
                         f"| {expected} | {detail} | {ms} |")
        lines += ["", f"Tạo lúc {finished.isoformat()} (UTC). Không chạy ETL, DDL hay DML.", ""]
        md_path.write_text("\n".join(lines), encoding="utf-8")
        return json_path, md_path


def timed(r: Reporter, test_id: str, name: str, layer: str, expected: str,
          fn: Callable[[], tuple[str, Any] | tuple[str, Any, str]]) -> str:
    """Chạy một kiểm tra; fn trả (status, actual[, note]). Lỗi truy vấn được ghi FAIL."""
    started = time.monotonic()
    try:
        result = fn()
        status, actual = result[0], result[1]
        note = result[2] if len(result) > 2 else ""
    except Exception as exc:  # lỗi truy vấn là lỗi kiểm thử, không làm dừng runner
        status, actual, note = "FAIL", None, f"{type(exc).__name__}: {str(exc)[:300]}"
    r.add(test_id, name, layer, status, expected, actual, note, int((time.monotonic() - started) * 1000))
    return status


# --------------------------------------------------------------------------- tiện ích DB
def db_path() -> Path:
    return Path(os.environ.get("DUCKDB_PATH") or DEFAULT_DB)


def row_number_moments_sql(relation: str, file_col: str, row_col: str) -> str:
    """File có số thứ tự dòng không phải đúng 1..N (trả về tên file lỗi).

    Ngoài min = 1, max = N và tổng = N(N+1)/2, so thêm tổng bình phương = N(N+1)(2N+1)/6.
    Chỉ so tổng thì một dòng trùng có thể bù đúng một dòng mất (vd nạp trùng dòng 12 và 18,
    mất dòng 10 và 20: số dòng, min, max, tổng đều không đổi). Muốn lọt qua cả tổng bình phương
    thì các dòng trùng và dòng mất phải trùng cả hai tổng, cần ít nhất 3 cặp được chọn đặc biệt.
    Chia nguyên (//) để so trên HUGEINT: phép / của DuckDB trả DOUBLE, mất chính xác khi > 2^53.
    Chạy dưới 2 giây trên ~90 triệu dòng; kiểm tra chắc chắn tuyệt đối là row_number_distinct_sql.
    """
    return f"""
        select {file_col} from {relation} group by 1
        having min({row_col}) <> 1 or max({row_col}) <> count(*)
            or sum({row_col}) <> count(*)::hugeint * (count(*) + 1) // 2
            or sum({row_col}::hugeint * {row_col})
               <> count(*)::hugeint * (count(*) + 1) * (2 * count(*) + 1) // 6
    """


def row_number_distinct_sql(relation: str, file_col: str, row_col: str) -> str:
    """File có số thứ tự dòng bị trùng (đếm distinct, ~25-30 s trên ~90 triệu dòng).

    Kết hợp với min = 1, max = N của row_number_moments_sql: N số khác nhau nằm trong [1, N]
    thì đúng là 1..N, nên không thể có dòng trùng bù dòng mất.
    """
    return f"""
        select {file_col} from {relation} group by 1
        having count(distinct {row_col}) <> count(*)
    """


def q(conn: Any, sql: str, params: list[Any] | None = None) -> list[tuple[Any, ...]]:
    return conn.execute(sql, params or []).fetchall()


def q1(conn: Any, sql: str, params: list[Any] | None = None) -> Any:
    return q(conn, sql, params)[0][0]


def relation_exists(conn: Any, relation: str) -> bool:
    schema, name = relation.split(".")
    return bool(q1(conn, """
        select count(*) from information_schema.tables where table_schema = ? and table_name = ?
    """, [schema, name]))


def columns(conn: Any, relation: str) -> dict[str, tuple[str, str]]:
    schema, name = relation.split(".")
    rows = q(conn, """
        select column_name, data_type, is_nullable from information_schema.columns
        where table_schema = ? and table_name = ?
    """, [schema, name])
    return {c: (t, n) for c, t, n in rows}


# --------------------------------------------------------------------------- preflight
def run_config_check(r: Reporter) -> None:
    """PF-CFG-01 (#32, #35): hai file cấu hình đọc được và mapping khớp hợp đồng schema raw."""
    problems = []
    try:
        start, end = analysis_period()
        period = f"kỳ {start:%Y-%m}..{add_months(end, -1):%Y-%m}"
    except Exception as e:  # noqa: BLE001
        problems.append(str(e))
        period = "kỳ lỗi"
    try:
        with MAPPING_FILE.open(encoding="utf-8-sig", newline="") as f:
            mapping = {row["target_column"].strip(): row["data_type"].strip().upper() for row in csv.DictReader(f)}
        contract = {c: t for c, t in RAW_CONTRACT["raw.yellow_tripdata"].items()
                    if c not in ("source_file_name", "source_row_number", "batch_id", "load_datetime")}
        if mapping != contract:
            diff = sorted(set(mapping.items()) ^ set(contract.items()))
            problems.append(f"mapping khác hợp đồng raw: {diff}")
    except Exception as e:  # noqa: BLE001
        problems.append(f"{MAPPING_FILE.name}: {e}")
    r.add("PF-CFG-01", "Cấu hình kỳ phân tích và mapping cột hợp lệ", "Preflight",
          "PASS" if not problems else "FAIL",
          "analysis_period.csv đúng 1 dòng, ngày đầu tháng; raw_trip_column_mapping.csv khớp hợp đồng raw.yellow_tripdata",
          actual=f"{period}; mapping {len(RAW_CONTRACT['raw.yellow_tripdata']) - 4} cột" if not problems
          else "; ".join(problems))


def run_static_preflight(r: Reporter) -> None:
    missing = [name for name in REQUIRED_FILES if not (ROOT / name).is_file()]
    r.add("PF-REPO-01", "File cần thiết của repo", "Preflight", "PASS" if not missing else "FAIL",
          "DDL, pipeline Mage, project dbt và Zone CSV có trong repo",
          actual="đủ" if not missing else f"thiếu: {', '.join(missing)}")

    run_config_check(r)

    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8").lower()
    has_postgres = "image: postgres" in compose or "\n  postgres:" in compose
    has_duckdb = "duckdb_path" in compose
    r.add("PF-ENGINE-01", "Engine kho dữ liệu là DuckDB", "Preflight",
          "PASS" if has_duckdb and not has_postgres else "FAIL",
          "docker-compose.yml cấu hình DUCKDB_PATH và không còn service PostgreSQL",
          actual=f"duckdb_path={has_duckdb}; postgres_service={has_postgres}")

    docker = which("docker")
    if Path("/.dockerenv").exists():
        r.add("PF-COMPOSE-01", "docker compose config hợp lệ", "Preflight", "NOT APPLICABLE",
              "Kiểm tra khi chạy runner trên máy host", note="Runner đang chạy trong container.")
    elif docker is None:
        r.add("PF-COMPOSE-01", "docker compose config hợp lệ", "Preflight", "BLOCKED",
              "Docker CLI có sẵn", note="Không tìm thấy Docker CLI")
    else:
        proc = subprocess.run([docker, "compose", "config", "--quiet"], cwd=ROOT,
                              capture_output=True, text=True, timeout=60)
        r.add("PF-COMPOSE-01", "docker compose config hợp lệ", "Preflight",
              "PASS" if proc.returncode == 0 else "FAIL", "docker compose config --quiet thành công",
              actual="hợp lệ" if proc.returncode == 0 else proc.stderr.strip()[:300])


def open_readonly_connection(r: Reporter) -> Any:
    try:
        import duckdb
    except ImportError:
        r.add("PF-DB-DRIVER", "Thư viện duckdb", "Preflight", "BLOCKED", "duckdb 1.5.x import được",
              note="Không có duckdb; chạy runner trong container Mage (.\\tasks.ps1 qa).")
        return None
    version_ok = duckdb.__version__.startswith("1.5.")
    r.add("PF-DB-DRIVER", "Thư viện duckdb", "Preflight", "PASS" if version_ok else "FAIL",
          "duckdb 1.5.x (cùng phiên bản với Mage và dbt)", actual=duckdb.__version__)

    path = db_path()
    if not path.is_file():
        r.add("PF-DB-CONNECT", "Mở file DuckDB", "Preflight", "BLOCKED", "File database tồn tại",
              actual=str(path), note="Chưa chạy ingestion?")
        return None
    try:
        conn = duckdb.connect(str(path), read_only=True)
        conn.execute("set enable_progress_bar = false")
    except Exception as exc:
        r.add("PF-DB-CONNECT", "Mở file DuckDB", "Preflight", "BLOCKED", "Mở được ở chế độ read_only",
              actual=str(path), note=f"{type(exc).__name__}: {str(exc)[:300]} (pipeline Mage/dbt đang ghi?)")
        return None
    size_gb = path.stat().st_size / 1024 ** 3
    r.add("PF-DB-CONNECT", "Mở file DuckDB", "Preflight", "PASS", "Mở được ở chế độ read_only",
          actual=f"{path.name}; {size_gb:.2f} GB")

    # Chứng minh không ghi được: lệnh tạo bảng phải bị từ chối.
    try:
        conn.execute("create table main.__qa_write_probe (x integer)")
        r.add("PF-DB-READONLY", "Kết nối chỉ đọc", "Preflight", "FAIL", "Lệnh ghi bị từ chối",
              actual="lệnh ghi được chấp nhận")
    except Exception as exc:
        r.add("PF-DB-READONLY", "Kết nối chỉ đọc", "Preflight", "PASS", "Lệnh ghi bị từ chối",
              actual=type(exc).__name__)
    return conn


# --------------------------------------------------------------------------- smoke
def run_smoke(r: Reporter, conn: Any, scopes: list[str]) -> dict[str, bool]:
    """Trả về {tên tầng/bảng: smoke đạt} để gate các kiểm tra deep."""
    ok: dict[str, bool] = {}
    layer_of = {"raw": "raw", "stage": "stage", "fact": "fact", "olap": "olap", "snapshot": "dimension"}
    for group, relations in RELATIONS.items():
        if layer_of[group] not in scopes:
            continue
        for rel in relations:
            def check(rel: str = rel) -> tuple[str, Any]:
                if not relation_exists(conn, rel):
                    return "FAIL", "không tồn tại"
                n = q1(conn, f"select count(*) from {rel}")
                return ("PASS" if n > 0 else "FAIL"), f"rows={n:,}"
            status = timed(r, f"SM-{rel}", f"{rel} tồn tại và có dữ liệu", f"Smoke {group}",
                           "Đọc được, số dòng > 0", check)
            ok[rel] = status == "PASS"
    if "dimension" in scopes:
        for d in DIMENSIONS:
            def check_dim(d: dict[str, Any] = d) -> tuple[str, Any, str]:
                if not relation_exists(conn, d["table"]):
                    return "FAIL", "không tồn tại", ""
                missing = [c for c in d["cols"] if c not in columns(conn, d["table"])]
                unknown = q1(conn, f"select count(*) from {d['table']} where {d['sk']} = -1")
                good = not missing and unknown == 1
                return ("PASS" if good else "FAIL"), f"unknown_rows={unknown}", (f"thiếu cột {missing}" if missing else "")
            status = timed(r, f"SM-{d['name']}", f"{d['name']} đủ cột và có đúng một dòng Unknown (-1)",
                           "Smoke dimension", "Đủ cột; một dòng SK = -1", check_dim)
            ok[d["name"]] = status == "PASS"
    return ok


# --------------------------------------------------------------------------- deep: raw
def deep_raw(r: Reporter, conn: Any, large: bool) -> None:
    layer = "Deep raw"
    for i, (rel, contract) in enumerate(RAW_CONTRACT.items(), start=1):
        def check(rel: str = rel, contract: dict[str, str] = contract) -> tuple[str, Any]:
            actual = {c: t for c, (t, _n) in columns(conn, rel).items()}
            missing = sorted(set(contract) - set(actual))
            extra = sorted(set(actual) - set(contract))
            mismatch = sorted(c for c in set(contract) & set(actual) if contract[c] != actual[c])
            good = not (missing or extra or mismatch)
            return ("PASS" if good else "FAIL"), f"cột={len(actual)}; thiếu={missing}; thừa={extra}; sai_kiểu={mismatch}"
        timed(r, f"RAW-SCH-{i:02d}", f"Hợp đồng schema {rel}", layer, "Cột và kiểu khớp sql/ddl/02_create_raw.sql", check)

    def not_null() -> tuple[str, Any]:
        bad = [f"{rel}.{col}" for rel, col in RAW_NOT_NULL if columns(conn, rel).get(col, ("", "YES"))[1] != "NO"]
        return ("PASS" if not bad else "FAIL"), f"cột cho phép NULL: {bad}"
    timed(r, "RAW-CMP-01", "Cột kiểm toán NOT NULL theo schema", layer,
          "source_file_name, load_datetime NOT NULL ở cả hai bảng raw", not_null)

    def control() -> tuple[str, Any]:
        bad_counts, bad_rejects, success, total = q(conn, """
            select count(*) filter (where status = 'SUCCESS' and rows_read is distinct from rows_loaded),
                   count(*) filter (where status = 'SUCCESS' and coalesce(rows_rejected, 0) <> 0),
                   count(*) filter (where status = 'SUCCESS'), count(*)
            from control.etl_control
        """)[0]
        if success == 0:
            return "NOT APPLICABLE", "chưa có lượt nạp SUCCESS"
        return ("PASS" if bad_counts == bad_rejects == 0 else "FAIL"), \
            f"success={success}; tổng={total}; lệch_số_dòng={bad_counts}; có_reject={bad_rejects}"
    timed(r, "RAW-REC-01", "Nhật ký nạp thành công tự khớp", layer,
          "Lượt SUCCESS có rows_read = rows_loaded, rows_rejected = 0", control)

    def latest_failed() -> tuple[str, Any]:
        rows = q(conn, """
            select source_file_name from control.etl_control
            qualify row_number() over (partition by source_file_name order by control_id desc) = 1
               and status <> 'SUCCESS'
        """)
        return ("PASS" if not rows else "FAIL"), f"file_có_lượt_cuối_lỗi={[x[0] for x in rows]}"
    timed(r, "RAW-REC-02", "Lượt nạp gần nhất của mỗi file đều SUCCESS", layer,
          "Không file nào có lượt nạp cuối cùng FAILED", latest_failed)

    def file_counts() -> tuple[str, Any]:
        n = q1(conn, """
            with latest as (
                select source_file_name, rows_loaded from control.etl_control
                where status = 'SUCCESS' and pipeline_name = 'ingest_yellow_trips'
                qualify row_number() over (partition by source_file_name order by control_id desc) = 1
            ), observed as (
                select source_file_name, count(*) as n from raw.yellow_tripdata group by 1
            )
            select count(*) from latest l full join observed o using (source_file_name)
            where l.rows_loaded is distinct from o.n
        """)
        files = q1(conn, "select count(distinct source_file_name) from raw.yellow_tripdata")
        return ("PASS" if n == 0 else "FAIL"), f"file={files}; file_lệch={n}"
    timed(r, "RAW-REC-03", "Số dòng raw theo file = lượt nạp SUCCESS gần nhất", layer,
          "Mỗi file: count(*) trong raw = rows_loaded của lượt nạp cuối", file_counts)

    def row_numbers() -> tuple[str, Any]:
        bad = q(conn, row_number_moments_sql("raw.yellow_tripdata", "source_file_name", "source_row_number"))
        return ("PASS" if not bad else "FAIL"), f"file_lỗi={[x[0] for x in bad]}"
    timed(r, "RAW-DUP-01", "source_row_number liên tục 1..N trong mỗi file", layer,
          "Không nạp trùng, không mất dòng (min = 1, max = N, tổng = N(N+1)/2, tổng bình phương = N(N+1)(2N+1)/6)",
          row_numbers)

    if not large:
        r.add("RAW-DUP-02", "source_row_number không trùng trong mỗi file (đếm distinct)", layer, "NOT RUN",
              "Quét toàn bộ raw (~25 s); chạy với --include-large-scans")
        return

    def distinct_rows() -> tuple[str, Any]:
        bad = q(conn, row_number_distinct_sql("raw.yellow_tripdata", "source_file_name", "source_row_number"))
        return ("PASS" if not bad else "FAIL"), f"file_lỗi={[x[0] for x in bad]}"
    timed(r, "RAW-DUP-02", "source_row_number không trùng trong mỗi file (đếm distinct)", layer,
          "Mỗi file: count(distinct source_row_number) = count(*) (chặn chắc chắn dòng trùng bù dòng mất)",
          distinct_rows)


# --------------------------------------------------------------------------- deep: stage
def deep_stage(r: Reporter, conn: Any, large: bool) -> None:
    layer = "Deep stage"

    def same_count() -> tuple[str, Any]:
        raw_n = q1(conn, "select count(*) from raw.yellow_tripdata")
        stg_n = q1(conn, "select count(*) from stage.stg_yellow_taxi_trips")
        return ("PASS" if raw_n == stg_n else "FAIL"), f"raw={raw_n:,}; stage={stg_n:,}"
    timed(r, "STG-REC-01", "Staging giữ đủ dòng của raw", layer, "count(stage) = count(raw)", same_count)

    def zone_unique() -> tuple[str, Any]:
        dup, nulls = q(conn, """
            select count(*) - count(distinct location_id), count(*) filter (where location_id is null)
            from stage.stg_taxi_zone_lookup
        """)[0]
        return ("PASS" if dup == nulls == 0 else "FAIL"), f"trùng={dup}; null={nulls}"
    timed(r, "STG-KEY-01", "location_id của Zone Lookup duy nhất, không NULL", layer, "0 trùng, 0 NULL", zone_unique)

    if not large:
        r.add("STG-VAL-01", "Thống kê cờ chất lượng staging", layer, "NOT RUN",
              "Quét toàn bộ view staging; chạy với --include-large-scans")
        return

    def flags() -> tuple[str, Any, str]:
        cols = [c for c in columns(conn, "stage.stg_yellow_taxi_trips") if c.startswith("is_")]
        exprs = ", ".join(f"count(*) filter (where {c}) as {c}" for c in cols)
        null_exprs = " + ".join(f"count(*) filter (where {c} is null)" for c in cols)
        row = q(conn, f"select count(*), {exprs}, {null_exprs} from stage.stg_yellow_taxi_trips")[0]
        total, counts, null_flags = row[0], dict(zip(cols, row[1:-1])), row[-1]
        metrics = {"rows": total, **counts}
        # Cờ phải luôn true/false; số dòng của từng cờ chỉ được ghi nhận (không có ngưỡng nghiệp vụ).
        return ("PASS" if null_flags == 0 else "FAIL"), metrics, f"giá_trị_NULL_trong_cờ={null_flags}"
    timed(r, "STG-VAL-01", "Thống kê cờ chất lượng staging (cờ không NULL)", layer,
          "Mọi cờ is_* là true/false; ghi nhận số dòng từng cờ", flags)


# --------------------------------------------------------------------------- deep: dimension
def deep_dimension(r: Reporter, conn: Any, smoke: dict[str, bool], large: bool) -> None:
    layer = "Deep dimension"
    for d in DIMENSIONS:
        if not smoke.get(d["name"]):
            r.add(f"DIM-SCH-{d['name']}", f"{d['name']}: SK, khóa tự nhiên, Unknown", layer, "BLOCKED",
                  "Smoke của Dimension đạt trước", note="Smoke chưa đạt")
            continue

        def keys(d: dict[str, Any] = d) -> tuple[str, Any]:
            nat = ", ".join(d["natural"])
            null_nat = " or ".join(f"{c} is null" for c in d["natural"])
            rows, null_sk, dup_sk, null_natural = q(conn, f"""
                select count(*), count(*) filter (where {d['sk']} is null),
                       count(*) - count(distinct {d['sk']}), count(*) filter (where {null_nat})
                from {d['table']}
            """)[0]
            dup_nat = q1(conn, f"select count(*) from (select {nat} from {d['table']} group by all having count(*) > 1)")
            good = null_sk == dup_sk == null_natural == dup_nat == 0
            if d["expected_count"] is not None:
                good = good and rows == d["expected_count"]
            exp = f"; kỳ_vọng_rows={d['expected_count']}" if d["expected_count"] is not None else ""
            return ("PASS" if good else "FAIL"), \
                f"rows={rows}{exp}; sk_null={null_sk}; sk_trùng={dup_sk}; nk_null={null_natural}; nk_trùng={dup_nat}"
        timed(r, f"DIM-SCH-{d['name']}", f"{d['name']}: SK, khóa tự nhiên, số dòng", layer,
              f"SK và ({', '.join(d['natural'])}) không NULL, không trùng" +
              (f"; {d['expected_count']} dòng" if d["expected_count"] else ""), keys)

    if smoke.get("DimLocation"):
        def scd2() -> tuple[str, Any]:
            bad = q(conn, """
                with v as (
                    select locationid, versionno, validfrom, validto, iscurrent,
                           lead(validfrom) over (partition by locationid order by versionno) as next_from
                    from dds.dimlocation
                )
                select
                    (select count(*) from (select locationid from v group by 1
                                           having count(*) filter (where iscurrent) <> 1)),
                    count(*) filter (where next_from is not null and next_from <> validto),
                    count(*) filter (where versionno = 1 and validfrom <> timestamp '1900-01-01'),
                    count(*) filter (where iscurrent and validto <> timestamp '9999-12-31'),
                    count(*) filter (where versionno > 1)
                from v
            """)[0]
            cur, gap, first, open_to, extra_versions = bad
            good = cur == gap == first == open_to == 0
            return ("PASS" if good else "FAIL"), (f"id_sai_số_bản_hiện_hành={cur}; khe_hở/chồng_lấn={gap}; "
                                                  f"bản_đầu_sai_validfrom={first}; bản_hiện_hành_sai_validto={open_to}; "
                                                  f"số_phiên_bản_cũ={extra_versions}")
        timed(r, "DIM-SCD-01", "DimLocation SCD Type 2 hợp lệ", layer,
              "Mỗi LocationID: đúng 1 bản hiện hành, các bản nối liền, bản đầu từ 1900-01-01", scd2)

        def snapshot_match() -> tuple[str, Any]:
            snap, dim = q(conn, """
                select (select count(*) from snapshots.snap_taxi_zone_lookup),
                       (select count(*) from dds.dimlocation where locationsk > 0)
            """)[0]
            return ("PASS" if snap == dim else "FAIL"), f"snapshot={snap}; dimlocation(trừ dòng đặc biệt -1, -2, -3)={dim}"
        timed(r, "DIM-SCD-02", "DimLocation có đủ mọi phiên bản của snapshot", layer,
              "Số dòng snapshot = số dòng DimLocation (trừ dòng đặc biệt -1, -2, -3)", snapshot_match)

    # #30: tách Unknown thành -1 Unknown (khóa mồ côi), -2 Missing code (mã NULL), Unmapped code (mã lạ),
    # đặt tên vendor theo từ điển TLC 2025, payment 0 = Flex Fare, khu vực 264/265 ngoài bản đồ.
    def labels() -> tuple[str, Any]:
        v, p, rc, special, onmap = q(conn, """
            select (select count(*) from dds.dimvendor where vendorname <> case vendorid
                        when -1 then 'Unknown' when -2 then 'Missing code'
                        when 1 then 'Creative Mobile Technologies' when 2 then 'Curb Mobility'
                        when 6 then 'Myle Technologies' when 7 then 'Helix' else 'Unmapped code' end),
                   (select count(*) from dds.dimpaymenttype where (paymenttypeid = 0 and paymenttypename <> 'Flex Fare')
                        or (paymenttypeid not between -2 and 6 and paymenttypename <> 'Unmapped code')),
                   (select count(*) from dds.dimratecode where (ratecodeid = 99 and ratecodename <> 'Unknown')
                        or (ratecodeid not between -2 and 6 and ratecodeid <> 99 and ratecodename <> 'Unmapped code')),
                   (select count(*) from (
                        select vendorsk as sk, vendorname as n from dds.dimvendor
                        union all select paymenttypesk, paymenttypename from dds.dimpaymenttype
                        union all select ratecodesk, ratecodename from dds.dimratecode
                        union all select locationsk, borough from dds.dimlocation)
                    where sk = -2 and n <> 'Missing code'),
                   (select count(*) from dds.dimlocation where isonmap <> (locationid between 1 and 263))
        """)[0]
        good = v == p == rc == special == onmap == 0
        return ("PASS" if good else "FAIL"), (f"vendor_sai={v}; payment_sai={p}; ratecode_sai={rc}; "
                                              f"missing_code_sai={special}; isonmap_sai={onmap}")
    timed(r, "DIM-MAP-02", "Nhãn tách Unknown (#30)", layer,
          "Vendor theo từ điển TLC 2025, payment 0 = Flex Fare, ratecode 99 = Unknown, -2 = Missing code, "
          "mã lạ = Unmapped code, isonmap chỉ đúng với 1-263", labels)

    if not large:
        r.add("DIM-MAP-01", "Mọi mã trong staging có trong Dimension", layer, "NOT RUN",
              "Quét toàn bộ staging; chạy với --include-large-scans")
        return

    def mapping() -> tuple[str, Any]:
        misses = q(conn, """
            select
              (select count(distinct s.location_id) from stage.stg_taxi_zone_lookup s
                 where not exists (select 1 from dds.dimlocation d where d.locationid = s.location_id and d.iscurrent)),
              -- #30: mã nguồn âm được gán -3 Unmapped code ở Fact, không có dòng riêng trong Dimension.
              (select count(distinct vendor_id) from stage.stg_yellow_taxi_trips s where vendor_id >= 0
                 and not exists (select 1 from dds.dimvendor d where d.vendorid = s.vendor_id)),
              (select count(distinct payment_type) from stage.stg_yellow_taxi_trips s where payment_type >= 0
                 and not exists (select 1 from dds.dimpaymenttype d where d.paymenttypeid = s.payment_type)),
              (select count(distinct ratecode_id) from stage.stg_yellow_taxi_trips s where ratecode_id >= 0
                 and not exists (select 1 from dds.dimratecode d where d.ratecodeid = s.ratecode_id))
        """)[0]
        names = ["location", "vendor", "payment", "ratecode"]
        detail = "; ".join(f"{n}_thiếu={m}" for n, m in zip(names, misses))
        return ("PASS" if not any(misses) else "FAIL"), detail
    timed(r, "DIM-MAP-01", "Mọi mã trong staging có trong Dimension", layer,
          "Location, vendor, payment, ratecode của staging đều có dòng Dimension", mapping)


# --------------------------------------------------------------------------- deep: fact
def deep_fact(r: Reporter, conn: Any, large: bool) -> None:
    layer = "Deep fact"

    def unknown_keys() -> tuple[str, Any]:
        exprs = ", ".join(f"count(*) filter (where {k} = -1) as {k}" for k in FACT_KEYS)
        row = q(conn, f"select {exprs} from dds.facttaxitrip")[0]
        counts = {k: v for k, v in zip(FACT_KEYS, row) if v}
        return ("PASS" if not counts else "FAIL"), (counts or "không có khóa -1")
    timed(r, "FACT-KEY-01", "Fact không có khóa Unknown (-1)", layer,
          "0 dòng -1 ở cả 11 khóa (sau khi thêm nhóm NONE và mở rộng DimDate)", unknown_keys)

    def measures() -> tuple[str, Any]:
        period_start, period_end = analysis_period()
        row = q(conn, """
            select count(*) filter (where totaltrips <> 1),
                   count(*) filter (where dropoffdatetime <= pickupdatetime),
                   count(*) filter (where pickupdatetime < ?::timestamp or pickupdatetime >= ?::timestamp),
                   count(*) filter (where fareamount < 0 or totalamount < 0 or tripdistance < 0),
                   count(*) filter (where totalamount is null or fareamount is null)
            from dds.facttaxitrip
        """, [period_start, period_end])[0]
        names = ["totaltrips_khác_1", "trả_không_sau_đón", "đón_ngoài_kỳ", "giá_trị_âm", "tiền_null"]
        detail = dict(zip(names, row))
        return ("PASS" if not any(row) else "FAIL"), detail
    timed(r, "FACT-VAL-01", "Measure của Fact tuân thủ quy tắc is_valid_for_fact", layer,
          "TotalTrips = 1; trả sau đón; đón trong kỳ phân tích (analysis_period.csv); tiền, quãng đường không âm",
          measures)

    if not large:
        for test_id, name in [("FACT-REC-01", "Fact theo file khớp staging is_valid_for_fact"),
                              ("FACT-DUP-01", "Fact không trùng (file, sourcerownumber)"),
                              ("FACT-REF-01", "Mọi khóa của Fact có trong Dimension")]:
            r.add(test_id, name, layer, "NOT RUN", "Quét toàn bộ staging/Fact; chạy với --include-large-scans")
        return

    def per_file() -> tuple[str, Any]:
        rows = q(conn, """
            with s as (select source_file_name f, count(*) n, sum(source_row_number) rn,
                              sum(source_row_number::hugeint * source_row_number) rq
                       from stage.stg_yellow_taxi_trips where is_valid_for_fact group by 1),
                 t as (select sourcefilename f, count(*) n, sum(sourcerownumber) rn,
                              sum(sourcerownumber::hugeint * sourcerownumber) rq
                       from dds.facttaxitrip group by 1)
            select coalesce(s.f, t.f), s.n, t.n from s full join t on s.f = t.f
            where s.n is distinct from t.n or s.rn is distinct from t.rn or s.rq is distinct from t.rq
        """)
        total = q1(conn, "select count(*) from dds.facttaxitrip")
        return ("PASS" if not rows else "FAIL"), f"fact_rows={total:,}; file_lệch={rows}"
    # So số dòng, tổng và tổng bình phương source_row_number theo file: bắt nạp trùng, mất dòng do
    # join, dòng bị thay bằng dòng khác, file thiếu/thừa, kể cả một dòng trùng bù đúng một dòng mất
    # (tổng không đổi nhưng tổng bình phương đổi). Rẻ hơn nhiều so với so khớp (file, row) trên ~85 triệu dòng.
    timed(r, "FACT-REC-01", "Fact theo file khớp staging is_valid_for_fact", layer,
          "Mỗi file: số dòng, tổng và tổng bình phương sourcerownumber bằng staging", per_file)

    def fact_distinct() -> tuple[str, Any]:
        # Đếm cặp distinct trên cả bảng (~20-80 s tùy máy), nhanh hơn count(distinct) theo từng file trên Fact.
        total, pairs = q(conn, """
            select (select count(*) from dds.facttaxitrip),
                   (select count(*) from (select distinct sourcefilename, sourcerownumber from dds.facttaxitrip))
        """)[0]
        return ("PASS" if total == pairs else "FAIL"), f"rows={total:,}; cặp_distinct={pairs:,}; dòng_trùng={total - pairs:,}"
    timed(r, "FACT-DUP-01", "Fact không trùng (file, sourcerownumber)", layer,
          "count(distinct (sourcefilename, sourcerownumber)) = count(*)", fact_distinct)

    def references() -> tuple[str, Any]:
        orphans = {}
        for key, (dim, sk) in FACT_KEYS.items():
            n = q1(conn, f"select count(*) from dds.facttaxitrip f anti join {dim} d on d.{sk} = f.{key}")
            if n:
                orphans[key] = n
        return ("PASS" if not orphans else "FAIL"), (orphans or "không có khóa mồ côi")
    timed(r, "FACT-REF-01", "Mọi khóa của Fact có trong Dimension", layer,
          "0 khóa mồ côi ở cả 11 khóa ngoại", references)


# --------------------------------------------------------------------------- deep: olap
def deep_olap(r: Reporter, conn: Any) -> None:
    layer = "Deep olap"

    def contract() -> tuple[str, Any]:
        missing, hugeint = {}, {}
        for mart, required in MART_CONTRACT.items():
            cols = columns(conn, mart)
            lack = [c for c in required if c not in cols]
            # HUGEINT (int128, kết quả sum(int) của DuckDB) Power BI không đọc được.
            big = [c for c, (t, _n) in cols.items() if t == "HUGEINT"]
            if lack:
                missing[mart] = lack
            if big:
                hugeint[mart] = big
        good = not missing and not hugeint
        return ("PASS" if good else "FAIL"), (f"thiếu_cột={missing}; cột_HUGEINT={hugeint}" if not good
                                              else f"đủ cột ở {len(MART_CONTRACT)} mart; không có HUGEINT")
    timed(r, "OLAP-SCH-01", "Mart đủ cột Power BI cần, không có kiểu HUGEINT", layer,
          "Mỗi mart có mọi cột trong MART_CONTRACT (gồm cột mới #6, #7, #12); không cột nào kiểu HUGEINT",
          contract)

    def reconcile() -> tuple[str, Any]:
        f_trips, f_pax, f_rev = q(conn, """
            select sum(totaltrips), sum(passengercount), sum(totalamount) from dds.facttaxitrip
        """)[0]
        bad = {}
        marts = [(m, "") for m in ["mart_trips_daily", "mart_routes_monthly", "mart_trip_profile", "mart_monthly_kpi"]]
        marts += [("mart_hourly_activity", "pickup"), ("mart_hourly_activity", "dropoff")]
        for mart, role in marts:
            where = f"where activity_role = '{role}'" if role else ""
            trips, pax, rev = q(conn, f"""
                select sum(total_trips), sum(total_passengers), sum(total_revenue) from olap.{mart} {where}
            """)[0]
            if trips != f_trips or pax != f_pax or rev is None or abs(rev - f_rev) >= 1:
                bad[f"{mart}{':' + role if role else ''}"] = {"trips": trips, "passengers": pax, "revenue": rev}
        return ("PASS" if not bad else "FAIL"), (bad or f"trips={f_trips:,}; revenue={f_rev:,.2f} khớp ở 6 mục")
    timed(r, "OLAP-REC-01", "Tổng của mọi mart khớp Fact", layer,
          "Số chuyến, hành khách bằng nhau; doanh thu lệch < 1 USD", reconcile)

    def kpi_months() -> tuple[str, Any]:
        n, dup, first, last, gaps = q(conn, """
            select count(*), count(*) - count(distinct month_start), min(month_start), max(month_start),
                   count(*) filter (where month_start > (select min(month_start) from olap.mart_monthly_kpi)
                                      and prev_month_trips is null)
            from olap.mart_monthly_kpi
        """)[0]
        return ("PASS" if dup == 0 and gaps == 0 else "FAIL"), \
            f"tháng={n}; từ={first}; đến={last}; trùng={dup}; tháng_thiếu_kỳ_trước={gaps}"
    timed(r, "OLAP-KPI-01", "mart_monthly_kpi: tháng duy nhất, liên tục", layer,
          "Không trùng tháng; mọi tháng (trừ tháng đầu) có số liệu tháng trước", kpi_months)


# --------------------------------------------------------------------------- main
def main() -> int:
    parser = argparse.ArgumentParser(description="Runner QA chỉ đọc cho kho NYC Taxi trên DuckDB")
    parser.add_argument("--suite", choices=["static", "preflight", "smoke", "deep", "all"], default="smoke")
    parser.add_argument("--scope", choices=["all", *SCOPES], default="all")
    parser.add_argument("--include-large-scans", action="store_true",
                        help="Chạy các kiểm tra quét toàn bộ staging/Fact (thống kê cờ, ánh xạ mã, đối chiếu theo file)")
    args = parser.parse_args()
    scopes = SCOPES if args.scope == "all" else [args.scope]
    large = args.include_large_scans

    r = Reporter(args.suite, args.scope, large)
    run_static_preflight(r)
    conn = None
    if args.suite != "static":
        conn = open_readonly_connection(r)
    if conn is not None and args.suite in ("smoke", "deep", "all"):
        run_deep = args.suite in ("deep", "all")
        needed = {dep for s in scopes for dep in GATE_DEPENDENCIES.get(s, [])} if run_deep else set()
        smoke = run_smoke(r, conn, [s for s in SCOPES if s in scopes or s in needed])
        if run_deep:
            # Gate: chỉ chạy deep của một tầng khi mọi bảng của tầng đó qua smoke.
            gates = {
                "raw": all(smoke.get(x) for x in RELATIONS["raw"]),
                "stage": all(smoke.get(x) for x in RELATIONS["raw"] + RELATIONS["stage"]),
                "fact": all(smoke.get(x) for x in RELATIONS["stage"] + RELATIONS["fact"])
                        and all(smoke.get(d["name"]) for d in DIMENSIONS),
                "olap": all(smoke.get(x) for x in RELATIONS["fact"] + RELATIONS["olap"]),
            }
            runners = [("raw", lambda: deep_raw(r, conn, large)), ("stage", lambda: deep_stage(r, conn, large)),
                       ("dimension", lambda: deep_dimension(r, conn, smoke, large)),
                       ("fact", lambda: deep_fact(r, conn, large)), ("olap", lambda: deep_olap(r, conn))]
            for scope, run in runners:
                if scope not in scopes:
                    continue
                if gates.get(scope, True):
                    run()
                else:
                    r.add(f"DEEP-{scope.upper()}", f"Kiểm tra deep tầng {scope}", f"Deep {scope}", "BLOCKED",
                          "Smoke của tầng (và tầng phụ thuộc) đạt trước", note="Smoke chưa đạt")
    elif conn is None and args.suite in ("smoke", "deep", "all"):
        r.add("SM-ALL", "Smoke/deep", "Smoke", "BLOCKED", "Mở được database", note="Preflight không mở được database")
    if conn is not None:
        conn.close()

    json_path, md_path = r.save()
    print(f"Suite: {r.suite}; phạm vi: {r.scope}; quét lớn: {large}; kết quả: {r.overall()}")
    print("Số lượng: " + ", ".join(f"{k}={v}" for k, v in r.counts().items()))
    for t in r.tests:
        if t["status"] in ("FAIL", "BLOCKED"):
            kind = "" if t["status"] == "FAIL" else (" (bắt buộc)" if t["mandatory"] else " (không bắt buộc)")
            print(f"  {t['status']}{kind}: {t['test_id']} {t['name']} -> {t['actual']} {t['note']}")
    print(f"JSON: {json_path.relative_to(ROOT)}")
    print(f"Markdown: {md_path.relative_to(ROOT)}")
    return r.exit_code()


if __name__ == "__main__":
    raise SystemExit(main())
