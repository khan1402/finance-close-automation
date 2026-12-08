-- One row per GL journal line. pl_amount uses natural signs:
-- revenue and expenses are both positive, so they can be compared to budget directly.
select
    g.entry_id,
    g.line_no,
    g.posting_date,
    g.period,
    g.entity_code,
    g.account_code,
    g.cost_center_code,
    g.debit,
    g.credit,
    g.debit - g.credit                                  as amount,
    case a.account_type
        when 'revenue' then g.credit - g.debit
        when 'expense' then g.debit - g.credit
    end                                                 as pl_amount,
    g.reference,
    g.description,
    g.source
from {{ ref('stg_gl') }} as g
join {{ ref('dim_account') }} as a using (account_code)
