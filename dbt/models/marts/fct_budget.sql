select
    period,
    cast(period || '-01' as date)   as period_start_date,
    entity_code,
    account_code,
    cost_center_code,
    amount
from {{ ref('stg_budget') }}
