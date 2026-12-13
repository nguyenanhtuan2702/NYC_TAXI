-- DimDistanceGroup: nhóm tĩnh theo quãng đường (miles), dải liên tục, NUMERIC(10,4). Nhãn tiếng Anh (dashboard).
-- #37: biên theo đúng nhãn, không còn khe 5,0000 -> 5,0001:
--   SHORT  'Under 2 miles' : [0, 2)      -> 1,99 thuộc SHORT, 2,00 thuộc MEDIUM
--   MEDIUM '2-5 miles'     : [2, 5]      -> 5,00 thuộc MEDIUM
--   LONG   'Over 5 miles'  : (5, +∞)     -> 5,00005 và 5,01 thuộc LONG
-- mininclusive/maxinclusive cho biết mốc có thuộc nhóm không. Fact tra theo mindistance + mininclusive
-- (mốc dưới không thuộc nhóm thì dùng nextafter(mốc), số double nhỏ nhất lớn hơn mốc).
-- maxdistance của LONG (999999,9999) chỉ để hiển thị; Fact không dùng maxdistance.
{{ config(alias='dimdistancegroup') }}

select
    g.distancegroupsk,
    g.distancegroupcode::varchar(20)  as distancegroupcode,
    g.distancegroupname::varchar(50)  as distancegroupname,
    g.mindistance::numeric(10, 4)     as mindistance,
    g.maxdistance::numeric(10, 4)     as maxdistance,
    g.mininclusive,
    g.maxinclusive
from (values
    (-1, 'UNK',    'Unknown',          -1,          -1,          true,  true),
    ( 1, 'SHORT',  'Under 2 miles',     0.0000,      2.0000,     true,  false),
    ( 2, 'MEDIUM', '2-5 miles',         2.0000,      5.0000,     true,  true),
    ( 3, 'LONG',   'Over 5 miles',      5.0000, 999999.9999,     false, true)
) as g(distancegroupsk, distancegroupcode, distancegroupname, mindistance, maxdistance,
       mininclusive, maxinclusive)
