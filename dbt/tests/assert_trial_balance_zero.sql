-- The trial balance of each entity must net to zero.
select entity_code, sum(debit) - sum(credit) as difference
from {{ ref('stg_gl') }}
group by entity_code
having sum(debit) - sum(credit) <> 0
