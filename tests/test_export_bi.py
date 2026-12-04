"""Ca kiểm thử xuất BI cả bộ hoặc không gì cả (#17) và đóng gói (#21).

Chạy trong container Mage (đọc kho thật ở chế độ read_only, ghi ra thư mục tạm; không đụng data/bi):
  docker compose exec -T mage python /home/src/tests/test_export_bi.py

1. Xuất lần đầu (bộ rút gọn 7 Dimension + mart_monthly_kpi cho nhanh) -> có đủ file và manifest khớp.
2. Lỗi khi XUẤT ở bảng thứ 6 (bảng không tồn tại) -> mọi file và manifest giữ nguyên từng byte.
3. Lỗi khi CÔNG BỐ ở file thứ 3 (giả lập Power BI khóa file) -> khôi phục nguyên bộ cũ.
   Tiến trình bị kill giữa lúc công bố / giữa lúc khôi phục -> lần chạy sau trả về nguyên bộ cũ.
4. Xuất lại thành công + --zip -> manifest mới khớp file, ZIP chứa đúng bộ đó, không sót thư mục tạm.
"""
import hashlib
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = tempfile.mkdtemp(prefix='bi_export_test_')
os.environ['BI_EXPORT_DIR'] = OUT
spec = importlib.util.spec_from_file_location('export_bi', os.path.join(ROOT, 'powerbi', 'scripts', 'export_bi.py'))
bi = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bi)
bi.TABLES = [t for t in bi.TABLES if t.startswith('dds.')] + ['olap.mart_monthly_kpi']
results = []


def check(name, ok, detail=''):
    results.append((name, ok))
    print(f'[{"PASS" if ok else "FAIL"}] {name}' + (f' | {detail}' if detail else ''))


def snapshot():
    """sha256 của mọi file đang công bố (bỏ thư mục tạm)."""
    return {n: hashlib.sha256(open(os.path.join(OUT, n), 'rb').read()).hexdigest()
            for n in sorted(os.listdir(OUT)) if not n.startswith('.')}


def manifest_matches_files():
    m = json.load(open(os.path.join(OUT, '_manifest.json'), encoding='utf-8'))
    snap = snapshot()
    return all(snap.get(f'{n}.parquet') == t['sha256'] for n, t in m['tables'].items()), m


# 1. lần đầu
bi.main([])
ok, m1 = manifest_matches_files()
check('Xuất lần đầu: đủ file, manifest khớp sha256 từng file', ok and len(m1['tables']) == len(bi.TABLES))
before = snapshot()

# 2. lỗi khi xuất ở bảng thứ 6
good_tables = list(bi.TABLES)
bi.TABLES = good_tables[:5] + ['olap.bang_khong_ton_tai'] + good_tables[5:]
try:
    bi.main([])
    check('Lỗi khi xuất: phải báo lỗi', False)
except Exception:
    pass
check('Lỗi khi xuất bảng thứ 6: mọi file và manifest giữ nguyên từng byte', snapshot() == before)
check('Lỗi khi xuất: không sót thư mục tạm', not os.path.exists(os.path.join(OUT, '.staging')))
bi.TABLES = good_tables

# 3. lỗi khi công bố ở file thứ 3 đưa vào
real_move, calls = bi._move, {'in': 0}


def flaky_move(src, dst):
    if os.path.basename(os.path.dirname(src)) == '.staging':
        calls['in'] += 1
        if calls['in'] == 3:
            raise PermissionError('giả lập: Power BI đang khóa file')
    real_move(src, dst)


bi._move = flaky_move
try:
    bi.main([])
    check('Lỗi khi công bố: phải báo lỗi', False)
except PermissionError:
    pass
bi._move = real_move
check('Lỗi khi công bố file thứ 3: khôi phục nguyên bộ cũ', snapshot() == before)
check('Lỗi khi công bố: không sót .staging/.backup/nhật ký',
      not any(os.path.exists(os.path.join(OUT, d)) for d in ('.staging', '.backup', bi.JOURNAL)))


# 3b. Tiến trình bị NGẮT (Ctrl+C, kill, mất điện) giữa lúc công bố: BaseException bỏ qua mọi
#     `except Exception`, nên trạng thái để lại y như khi tiến trình chết thật.
class SimulatedKill(BaseException):
    pass


def kill_on(phase, nth):
    """phase: 'out' (chuyển bản cũ sang .backup), 'in' (đưa bản mới vào), 'restore' (khôi phục)."""
    seen = {'n': 0}

    def move(src, dst):
        parent = os.path.basename(os.path.dirname(src))
        cur = {'.staging': 'in', '.backup': 'restore'}.get(parent, 'out')
        if cur == phase:
            seen['n'] += 1
            if seen['n'] == nth:
                raise SimulatedKill(f'kill khi {phase} #{nth}')
        real_move(src, dst)
    return move


def killed_publish(phase, nth):
    bi._move = kill_on(phase, nth)
    try:
        bi.main([])
    except SimulatedKill:
        pass
    finally:
        bi._move = real_move


killed_publish('in', 3)
check('Bị kill khi đưa file mới thứ 3 vào: còn nhật ký và .backup (chưa bị xóa)',
      os.path.exists(os.path.join(OUT, bi.JOURNAL)) and os.path.isdir(os.path.join(OUT, '.backup')))
check('Bị kill: data/bi đang lẫn hai lượt (đúng là cần khôi phục)', snapshot() != before)
bi.main(['--recover-only'])
check('Lần chạy sau (--recover-only): trả về nguyên bộ cũ từng byte', snapshot() == before)
check('Sau khôi phục: không còn nhật ký/.backup',
      not any(os.path.exists(os.path.join(OUT, d)) for d in ('.backup', bi.JOURNAL)))

killed_publish('out', 2)
bi.TABLES = good_tables[:2] + ['olap.bang_khong_ton_tai']
try:
    bi.main([])                      # lần chạy kế tiếp: khôi phục trước, rồi mới xuất (và lỗi)
except Exception:
    pass
bi.TABLES = good_tables
check('Bị kill khi chuyển bản cũ thứ 2; lần chạy kế tiếp (xuất lỗi) vẫn khôi phục trước: bộ cũ nguyên vẹn',
      snapshot() == before)

killed_publish('in', 4)
bi._move = kill_on('restore', 2)
try:
    bi.recover()
except SimulatedKill:
    pass
bi._move = real_move
check('Bị kill cả khi đang khôi phục: nhật ký vẫn còn', os.path.exists(os.path.join(OUT, bi.JOURNAL)))
bi.recover()
check('Khôi phục lại lần nữa: nguyên bộ cũ từng byte', snapshot() == before)

# 3c. Bị ngắt ĐÚNG LÚC GHI NHẬT KÝ: file .tmp mới ghi được một nửa (JSON dở) và chưa kịp os.replace.
real_replace = os.replace


def kill_while_writing_journal(src, dst):
    if os.path.basename(str(dst)) == bi.JOURNAL:
        with open(src, 'r+', encoding='utf-8') as fh:   # cắt đôi: JSON dở dang như khi chết giữa lúc ghi
            size = len(fh.read())
            fh.truncate(size // 2)
        raise SimulatedKill('kill khi đang ghi nhật ký')
    real_replace(src, dst)


os.replace = kill_while_writing_journal
try:
    bi.main([])
except SimulatedKill:
    pass
finally:
    os.replace = real_replace
tmp_journal = os.path.join(OUT, bi.JOURNAL + '.tmp')
check('Bị kill lúc ghi nhật ký: chỉ có .tmp dở, chưa có nhật ký thật',
      os.path.exists(tmp_journal) and not os.path.exists(os.path.join(OUT, bi.JOURNAL)))
try:
    json.load(open(tmp_journal, encoding='utf-8'))
    partial = False
except ValueError:
    partial = True
check('File .tmp đúng là JSON dở dang (giả lập đúng tình huống)', partial)
check('Bị kill lúc ghi nhật ký: chưa file Parquet nào bị đổi', snapshot() == before)
try:
    bi.main(['--recover-only'])
    ok = True
except Exception as e:
    ok = False
    print('   lỗi:', e)
check('Lần chạy sau không lỗi vì JSON dở, dọn .tmp, bộ cũ nguyên vẹn',
      ok and not os.path.exists(tmp_journal) and snapshot() == before)

# 4. xuất lại + đóng gói
bi.main(['--zip'])
ok, m2 = manifest_matches_files()
check('Xuất lại: manifest mới, khớp sha256 từng file', ok and m2['exported_at_utc'] != m1['exported_at_utc'])
zips = [n for n in os.listdir(OUT) if n.endswith('.zip')]
check('--zip tạo đúng 1 gói', len(zips) == 1, str(zips))
if zips:
    with zipfile.ZipFile(os.path.join(OUT, zips[0])) as zf:
        packed = json.loads(zf.read('_manifest.json'))
        same = all(hashlib.sha256(zf.read(f'{n}.parquet')).hexdigest() == t['sha256']
                   for n, t in packed['tables'].items())
    check('ZIP chứa đúng bộ vừa công bố (manifest + Parquet khớp sha256)', packed == m2 and same)
check('Không sót file tạm', not [n for n in os.listdir(OUT) if n.startswith('.')])

shutil.rmtree(OUT, ignore_errors=True)
failed = [n for n, ok in results if not ok]
print(f'=== {len(results) - len(failed)}/{len(results)} PASS' + (f' | FAIL: {failed}' if failed else ''))
sys.exit(1 if failed else 0)
