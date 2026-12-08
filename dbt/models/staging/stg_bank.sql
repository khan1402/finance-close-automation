select
    txn_id,
    cast(booking_date as date)          as booking_date,
    strftime(cast(booking_date as date), '%Y-%m') as period,
    entity                              as entity_code,
    cast(amount as decimal(18, 2))      as amount,
    counterparty,
    reference,
    description
from {{ source('raw', 'bank') }}
