"""Xuất OLAP mart và Dimension từ DuckDB ra Parquet cho Power BI.

Chạy trong container Mage (có thư viện duckdb):
  docker compose exec -T mage python /home/src/powerbi/scripts/export_bi.py          # chỉ xuất
  docker compose exec -T mage python /home/src/powerbi/scripts/export_bi.py --zip    # xuất + đóng gói bàn giao
hoặc: .\\tasks.ps1 export-bi

- Mở database ở chế độ read_only: không ghi gì vào kho dữ liệu, nhưng vẫn không chạy được khi
  pipeline Mage/dbt đang ghi (DuckDB chỉ cho một tiến trình ghi).
- #17 Cả bộ hoặc không gì cả:
  1. Xuất đủ mọi bảng và _manifest.json vào thư mục tạm data/bi/.staging, đếm lại số dòng từng file.
     Lỗi ở bất kỳ bảng nào -> xóa thư mục tạm, data/bi giữ nguyên bộ cũ (kể cả manifest).
  2. Chỉ khi cả bộ đạt mới công bố, theo nhật ký data/bi/.publish_journal.json:
     a. ghi nhật ký (danh sách file, file nào đã có bản cũ) TRƯỚC khi đổi file nào, theo kiểu nguyên tử:
        ghi + fsync file .tmp rồi os.replace, nên nhật ký không bao giờ là JSON dở dang;
     b. chuyển bộ cũ sang data/bi/.backup, đưa bộ mới vào (manifest sau cùng);
     c. xóa nhật ký = điểm chốt; sau đó mới xóa .backup.
  3. Còn nhật ký nghĩa là lần công bố trước chưa chốt (lỗi, Ctrl+C, kill, mất điện): recover() trả về
     nguyên bộ cũ từ .backup. recover() chạy khi công bố lỗi và ở đầu MỌI lần chạy sau, trước khi đụng
     .backup. recover() chạy lại được nhiều lần: bị ngắt giữa lúc khôi phục thì lần sau làm tiếp.
  Ngoài khoảng ngắn đang đổi tên file, manifest luôn mô tả đúng các file Parquet nằm cạnh nó. Trong
  khoảng đó Power BI có thể thấy bộ thiếu file: KHÔNG refresh Power BI trong lúc đang chạy export.
- #21 --zip: đóng gói đúng bộ vừa công bố (Parquet + manifest) thành data/bi/NYC_Taxi_PowerBI_<giờ>.zip,
  ghi file tạm rồi đổi tên, đọc kiểm tra lại ZIP trước khi báo xong.
- Không xuất Fact (~85 triệu dòng): Power BI dùng các mart đã tổng hợp.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import time
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[2]
DB_PATH = Path(os.environ.get("DUCKDB_PATH") or ROOT / "data" / "warehouse" / "nyc_taxi.duckdb")
OUT_DIR = Path(os.environ.get("BI_EXPORT_DIR") or ROOT / "data" / "bi")
MANIFEST = "_manifest.json"
JOURNAL = ".publish_journal.json"
STAGING = ".staging"
BACKUP = ".backup"

TABLES = [
    "dds.dimdate",
    "dds.dimlocation",
    "dds.dimvendor",
    "dds.dimpaymenttype",
    "dds.dimratecode",
    "dds.dimpassengergroup",
    "dds.dimdistancegroup",
    "olap.mart_trips_daily",
    "olap.mart_hourly_activity",
    "olap.mart_routes_monthly",
    "olap.mart_trip_profile",
    "olap.mart_monthly_kpi",
]


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _move(src: Path, dst: Path) -> None:
    """Đổi tên một file (tách riêng để test giả lập lỗi khi công bố)."""
    os.replace(src, dst)


def export_to_staging(staging: Path) -> dict:
    """Bước 1: xuất cả bộ vào thư mục tạm. Ném lỗi nếu bất kỳ bảng nào không đạt."""
    staging.mkdir(parents=True)
    con = duckdb.connect(str(DB_PATH), read_only=True)
    try:
        con.execute("set enable_progress_bar = false")
        manifest = {"exported_at_utc": datetime.now(timezone.utc).isoformat(), "database": DB_PATH.name,
                    "tables": {}}
        for table in TABLES:
            name = table.split(".")[1]
            target = staging / f"{name}.parquet"
            started = time.monotonic()
            rows = con.execute(f"select count(*) from {table}").fetchone()[0]
            con.execute(f"copy (select * from {table}) to '{target.as_posix()}' (format parquet, compression zstd)")
            written = con.execute(f"select count(*) from read_parquet('{target.as_posix()}')").fetchone()[0]
            if written != rows:
                raise RuntimeError(f"{table}: số dòng ghi ra ({written}) khác số dòng nguồn ({rows})")
            size_kb = target.stat().st_size / 1024
            manifest["tables"][name] = {"source": table, "rows": rows, "size_kb": round(size_kb, 1),
                                        "sha256": _sha256(target)}
            print(f"{table:<28} {rows:>10,} dòng  {size_kb:>9,.1f} KB  {time.monotonic() - started:5.1f} s")
    finally:
        con.close()
    (staging / MANIFEST).write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return manifest


def _fsync_dir(path: Path) -> None:
    """fsync thư mục để lệnh đổi tên/xóa file nằm chắc trên đĩa (Linux; Windows không hỗ trợ thì bỏ qua)."""
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def _write_durable(path: Path, text: str) -> None:
    """Ghi nguyên tử: ghi + fsync file tạm rồi os.replace. Bị ngắt lúc nào thì `path` hoặc chưa có,
    hoặc là bản đầy đủ, không bao giờ là JSON dở dang. File tạm sót lại được main() dọn."""
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(text)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)
    _fsync_dir(path.parent)


def recover() -> bool:
    """Còn nhật ký -> lần công bố trước chưa chốt: trả về nguyên bộ cũ. Trả True nếu đã khôi phục.

    Chạy lại được: file cũ còn trong .backup thì đưa về (đè file mới nếu có); file vốn không có bản cũ
    thì xóa bản mới; file có bản cũ nhưng không còn trong .backup nghĩa là chưa bị chuyển đi hoặc đã
    được khôi phục ở lần trước, giữ nguyên. Nhật ký chỉ bị xóa sau khi khôi phục xong.
    """
    journal = OUT_DIR / JOURNAL
    if not journal.exists():
        return False
    plan = json.loads(journal.read_text(encoding="utf-8"))
    backup = OUT_DIR / BACKUP
    for name in plan["names"]:
        if (backup / name).exists():
            _move(backup / name, OUT_DIR / name)
        elif name not in plan["had_old"]:
            (OUT_DIR / name).unlink(missing_ok=True)
    _fsync_dir(OUT_DIR)                         # bộ cũ đã nằm chắc trên đĩa rồi mới bỏ nhật ký
    journal.unlink()
    _fsync_dir(OUT_DIR)
    shutil.rmtree(backup, ignore_errors=True)
    print(f"[RECOVER] Lần công bố {plan['exported_at_utc']} chưa chốt: đã trả data/bi về bộ trước đó")
    return True


def publish(staging: Path, manifest: dict) -> None:
    """Bước 2: thay bộ cũ bằng bộ mới theo nhật ký; lỗi giữa chừng thì khôi phục bộ cũ."""
    names = sorted(p.name for p in staging.iterdir() if p.name != MANIFEST) + [MANIFEST]  # manifest sau cùng
    backup = OUT_DIR / BACKUP
    shutil.rmtree(backup, ignore_errors=True)   # an toàn: main() đã recover() nên không còn nhật ký nào
    backup.mkdir()
    plan = {"exported_at_utc": manifest["exported_at_utc"], "names": names,
            "had_old": [n for n in names if (OUT_DIR / n).exists()]}
    _write_durable(OUT_DIR / JOURNAL, json.dumps(plan, ensure_ascii=False, indent=2))
    try:
        for name in plan["had_old"]:
            _move(OUT_DIR / name, backup / name)
        for name in names:
            _move(staging / name, OUT_DIR / name)
    except Exception:
        recover()
        raise
    _fsync_dir(OUT_DIR)                         # các lệnh đổi tên file đã nằm trên đĩa trước khi chốt
    (OUT_DIR / JOURNAL).unlink()                # điểm chốt: từ đây bộ mới là bộ chính thức
    _fsync_dir(OUT_DIR)
    shutil.rmtree(backup, ignore_errors=True)


def make_zip(manifest: dict) -> Path:
    """#21: đóng gói bộ vừa công bố; tên theo giờ xuất (giờ VN)."""
    vn = timezone(timedelta(hours=7))   # container chạy UTC; tên gói theo giờ VN như các gói trước
    local = datetime.fromisoformat(manifest["exported_at_utc"]).astimezone(vn).strftime("%Y%m%d_%H%M")
    final = OUT_DIR / f"NYC_Taxi_PowerBI_{local}.zip"
    tmp = OUT_DIR / f".{final.name}.tmp"
    names = [MANIFEST] + [f"{n}.parquet" for n in manifest["tables"]]
    with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_STORED) as zf:  # Parquet đã nén zstd
        for name in names:
            zf.write(OUT_DIR / name, name)
    with zipfile.ZipFile(tmp) as zf:
        bad = zf.testzip()
        packed = json.loads(zf.read(MANIFEST))
        listed = sorted(zf.namelist())
    if bad or packed != manifest or listed != sorted(names):
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"ZIP kiểm tra lại không khớp (file lỗi: {bad})")
    os.replace(tmp, final)
    return final


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--zip", action="store_true", help="đóng gói bộ vừa xuất để bàn giao (#21)")
    parser.add_argument("--recover-only", action="store_true",
                        help="chỉ khôi phục lần công bố bị ngắt (nếu có), không xuất")
    args = parser.parse_args(argv)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    # Lần trước bị ngắt giữa lúc công bố -> trả về bộ cũ TRƯỚC khi dọn bất cứ thứ gì.
    recover()
    staging = OUT_DIR / STAGING
    for leftover in (staging, OUT_DIR / BACKUP):  # không còn nhật ký: thư mục tạm cũ không còn giá trị
        shutil.rmtree(leftover, ignore_errors=True)
    for leftover in OUT_DIR.glob(".*.zip.tmp"):  # ZIP đóng gói dở (vd mất kết nối giữa chừng)
        leftover.unlink(missing_ok=True)
    # Nhật ký ghi dở: bị ngắt trước os.replace nên chưa có nhật ký và CHƯA đổi file Parquet nào.
    (OUT_DIR / (JOURNAL + ".tmp")).unlink(missing_ok=True)
    if args.recover_only:
        return 0
    try:
        manifest = export_to_staging(staging)
        publish(staging, manifest)
    except Exception as e:
        print(f"[FAILED] Xuất BI lỗi, data/bi giữ nguyên bộ trước: {e}")
        raise
    finally:
        shutil.rmtree(staging, ignore_errors=True)   # .backup KHÔNG xóa ở đây: nó do nhật ký quản lý
    print(f"Đã xuất và công bố {len(TABLES)} bảng vào {OUT_DIR} (manifest {manifest['exported_at_utc']})")
    if args.zip:
        print(f"Đã đóng gói: {make_zip(manifest)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
