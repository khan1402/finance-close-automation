select
    entry_id,
    cast(line_no as integer)                    as line_no,
    cast(posting_date as date)                  as posting_date,
    period,
    entity                                      as entity_code,
    account                                     as account_code,
    coalesce(nullif(cost_center, ''), 'NONE')   as cost_center_code,
    cast(debit as decimal(18, 2))               as debit,
    cast(credit as decimal(18, 2))              as credit,
    reference,
    description,
    source
from {{ source('raw', 'gl') }}
