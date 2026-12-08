select
    invoice_id,
    entity                                      as entity_code,
    customer_id,
    period,
    cast(invoice_date as date)                  as invoice_date,
    cast(due_date as date)                      as due_date,
    cast(subscription_amount as decimal(18, 2)) as subscription_amount,
    cast(usage_amount as decimal(18, 2))        as usage_amount,
    cast(total_amount as decimal(18, 2))        as total_amount
from {{ source('raw', 'ar_invoices') }}
