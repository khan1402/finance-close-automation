select
    period,
    entity                                          as entity_code,
    customer_id,
    cast(planned_subscription as decimal(18, 2))    as planned_subscription,
    cast(planned_usage as decimal(18, 2))           as planned_usage
from {{ source('raw', 'revenue_plan') }}
