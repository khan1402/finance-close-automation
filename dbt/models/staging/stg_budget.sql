select
    period,
    entity                                      as entity_code,
    account                                     as account_code,
    coalesce(nullif(cost_center, ''), 'NONE')   as cost_center_code,
    cast(amount as decimal(18, 2))              as amount
from {{ source('raw', 'budget') }}
