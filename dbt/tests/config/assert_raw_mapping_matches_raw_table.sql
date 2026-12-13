-- Mapping cột (#35): seed raw_trip_column_mapping phải khớp đúng các cột nghiệp vụ của
-- raw.yellow_tripdata (bảng do sql/ddl/02_create_raw.sql tạo), cả tên lẫn kiểu. Bộ nạp raw đọc file CSV
-- này để dựng câu INSERT; sửa mapping mà quên DDL (hoặc ngược lại) thì test này báo trước.
-- Test PASS khi truy vấn không trả về dòng nào.
with mapping as (
    select target_column as column_name, upper(data_type) as data_type
    from {{ ref('raw_trip_column_mapping') }}
),

tbl as (
    select column_name, upper(data_type) as data_type
    from information_schema.columns
    where table_schema = '{{ source('raw', 'yellow_tripdata').schema }}'
      and table_name = '{{ source('raw', 'yellow_tripdata').identifier }}'
      and column_name not in ('source_file_name', 'source_row_number', 'batch_id', 'load_datetime')
)

select coalesce(m.column_name, t.column_name) as column_name,
       m.data_type as mapping_type,
       t.data_type as table_type,
       case when t.column_name is null then 'có trong mapping, không có trong bảng raw'
            when m.column_name is null then 'có trong bảng raw, chưa có trong mapping'
            else 'kiểu khác nhau' end as loi
from mapping m
full join tbl t on t.column_name = m.column_name
where m.column_name is null or t.column_name is null or m.data_type <> t.data_type
