select
    period,
    customer_id,
    entity                              as entity_code,
    cast(units as integer)              as units,
    cast(unit_price as decimal(10, 2))  as unit_price,
    cast(amount as decimal(18, 2))      as amount
from {{ source('raw', 'usage') }}
