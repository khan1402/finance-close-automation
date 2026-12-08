select
    vendor_code,
    name                                as vendor_name,
    entity                              as entity_code,
    account                             as account_code,
    cost_center                         as cost_center_code,
    cast(payment_terms_days as integer) as payment_terms_days
from {{ source('raw', 'vendors') }}
