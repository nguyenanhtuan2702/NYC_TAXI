-- Mỗi file phải có source_row_number chạy liên tục 1..N, không trùng, không thiếu.
-- Ingestion sinh source_row_number = file_row_number + 1 nên điều kiện trên luôn đúng
-- nếu mỗi file được nạp đúng một lần.
--
-- Kiểm tra theo từng file bằng min = 1, max = N, tổng = N(N+1)/2 và tổng bình phương
-- = N(N+1)(2N+1)/6 thay vì GROUP BY (source_file_name, source_row_number): không cần bảng băm
-- ~90 triệu khóa (đo ngày 18/11/2026: 122 s -> dưới 1 s).
-- Tổng bình phương để bắt dòng trùng bù đúng dòng mất: vd nạp trùng dòng 12 và 18 nhưng mất
-- dòng 10 và 20 thì số dòng, min, max và tổng đều không đổi, chỉ tổng bình phương đổi
-- (100 + 400 = 500 so với 144 + 324 = 468).
-- Chia nguyên (//) để so trên HUGEINT: phép / của DuckDB trả DOUBLE, mất chính xác khi > 2^53.
-- Kiểm tra tuyệt đối (đếm distinct) nằm trong runner QA: RAW-DUP-02, FACT-DUP-01 (.\tasks.ps1 qa full).
-- PASS khi không trả về dòng nào.
select
    source_file_name,
    count(*)                                                as so_dong,
    min(source_row_number)                                  as rn_min,
    max(source_row_number)                                  as rn_max,
    sum(source_row_number)                                  as rn_sum,
    sum(source_row_number::hugeint * source_row_number)     as rn_sum_sq
from {{ ref('stg_yellow_taxi_trips') }}
group by 1
having min(source_row_number) <> 1
    or max(source_row_number) <> count(*)
    or sum(source_row_number) <> count(*)::hugeint * (count(*) + 1) // 2
    or sum(source_row_number::hugeint * source_row_number)
       <> count(*)::hugeint * (count(*) + 1) * (2 * count(*) + 1) // 6
