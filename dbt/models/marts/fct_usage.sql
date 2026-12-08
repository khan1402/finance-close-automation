select
    u.period,
    cast(u.period || '-01' as date) as period_start_date,
    u.customer_id,
    c.customer_name,
    u.entity_code,
    u.units,
    u.unit_price,
    u.amount
from {{ ref('stg_usage') }} as u
join {{ ref('dim_customer') }} as c using (customer_id)
