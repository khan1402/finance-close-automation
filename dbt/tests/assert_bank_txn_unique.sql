-- Each bank transaction ID must be unique.
select txn_id, count(*) as n
from {{ ref('stg_bank') }}
group by txn_id
having count(*) > 1
