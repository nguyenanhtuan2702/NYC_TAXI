# Tải Yellow Taxi của kỳ phân tích (dbt/seeds/analysis_period.csv, hiện 2024-01..2025-12: 24 file Parquet) vào data/raw.
#   .\data\download_raw.ps1           # chỉ tải file còn thiếu
#   .\data\download_raw.ps1 -Force    # tải lại mọi file (bản cũ giữ nguyên tới khi bản mới tải đủ)
# Tải vào <file>.tmp, kiểm đủ kích thước rồi mới thay bản cũ. Cuối lượt in tổng kết; còn file lỗi
# thì thoát với mã 1 (#25) để script/CI gọi nó biết lượt tải chưa xong.
param([switch]$Force)

$ProgressPreference = 'SilentlyContinue'
$dest = Join-Path $PSScriptRoot 'raw'
New-Item -ItemType Directory -Force -Path $dest | Out-Null
$failed = @()
$ok = 0
$skipped = 0

# Kỳ phân tích đọc từ cùng file cấu hình với Mage và dbt (#32).
$period = @(Import-Csv (Join-Path $PSScriptRoot '..\dbt\seeds\analysis_period.csv') -Encoding UTF8)
if ($period.Count -ne 1) { throw "analysis_period.csv phải có đúng 1 dòng" }
$first = [datetime]::ParseExact($period[0].start_month, 'yyyy-MM-dd', $null)
$last = [datetime]::ParseExact($period[0].end_month, 'yyyy-MM-dd', $null)
$months = @()
for ($d = $first; $d -le $last; $d = $d.AddMonths(1)) { $months += $d }

foreach ($d in $months) {
  $f = "yellow_tripdata_{0:yyyy-MM}.parquet" -f $d
  $out = Join-Path $dest $f
  $tmp = "$out.tmp"
  if ((Test-Path $out) -and -not $Force) {
    if ((Get-Item $out).Length -eq 0) {
      Write-Host "LOI  $f : file local rỗng, chạy lại với -Force"
      $failed += $f
    } else {
      Write-Host "SKIP $f"
      $skipped++
    }
    continue
  }
  try {
    $resp = Invoke-WebRequest "https://d37ci6vzurychx.cloudfront.net/trip-data/$f" -OutFile $tmp -PassThru
    $expected = $resp.Headers['Content-Length']
    if ($expected -is [array]) { $expected = $expected[0] }
    $size = (Get-Item $tmp).Length
    if ($size -eq 0) { throw "tải về 0 byte" }
    if ($expected -and [int64]$expected -ne $size) { throw "tải thiếu: $size/$expected byte" }
    Move-Item -Force $tmp $out
    Write-Host "OK   $f ($size byte)"
    $ok++
  } catch {
    Write-Host "LOI  $f : $($_.Exception.Message)"
    Remove-Item $tmp -ErrorAction SilentlyContinue
    $failed += $f
  }
}

Write-Host ("=== TỔNG KẾT: tải {0} | bỏ qua {1} | lỗi {2} {3}" -f $ok, $skipped, $failed.Count, ($failed -join ', '))
if ($failed.Count -gt 0) { exit 1 }
