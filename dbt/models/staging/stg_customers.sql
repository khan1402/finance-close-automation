select
    customer_id,
    name                                        as customer_name,
    entity                                      as entity_code,
    cast(subscription_fee as decimal(18, 2))    as subscription_fee,
    cast(unit_price as decimal(10, 2))          as unit_price,
    cast(base_units as integer)                 as base_units,
    go_live_month,
    planned_go_live_month
from {{ source('raw', 'customers') }}
