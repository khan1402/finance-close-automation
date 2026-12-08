select
    customer_id,
    customer_name,
    entity_code,
    subscription_fee,
    unit_price,
    go_live_month,
    planned_go_live_month,
    go_live_month <> planned_go_live_month as go_live_delayed
from {{ ref('stg_customers') }}
