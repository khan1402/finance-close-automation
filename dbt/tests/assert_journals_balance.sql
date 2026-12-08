-- Every journal entry must balance: total debits = total credits.
select entry_id, sum(debit) as debits, sum(credit) as credits
from {{ ref('stg_gl') }}
group by entry_id
having sum(debit) <> sum(credit)
