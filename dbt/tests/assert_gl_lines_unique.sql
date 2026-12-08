-- A journal line (entry_id + line_no) must appear only once.
select entry_id, line_no, count(*) as n
from {{ ref('stg_gl') }}
group by entry_id, line_no
having count(*) > 1
