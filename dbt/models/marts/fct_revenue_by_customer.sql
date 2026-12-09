-- Revenue actual (invoiced) vs plan per customer and month.
with actual as (
    select period, entity_code, customer_id, max(invoice_id) as invoice_id,
           sum(subscription_amount) as actual_subscription, sum(usage_amount) as actual_usage
    from {{ ref('stg_ar_invoices') }}
    group by all
),

plan as (
    select period, entity_code, customer_id, planned_subscription, planned_usage
    from {{ ref('stg_revenue_plan') }}
),

joined as (
    select
        coalesce(a.period, p.period)                as period,
        coalesce(a.entity_code, p.entity_code)      as entity_code,
        coalesce(a.customer_id, p.customer_id)      as customer_id,
        a.invoice_id,
        coalesce(a.actual_subscription, 0)          as actual_subscription,
        coalesce(p.planned_subscription, 0)         as planned_subscription,
        coalesce(a.actual_usage, 0)                 as actual_usage,
        coalesce(p.planned_usage, 0)                as planned_usage
    from actual as a
    full outer join plan as p using (period, entity_code, customer_id)
)

select
    j.*,
    cast(j.period || '-01' as date)                         as period_start_date,
    c.customer_name,
    j.actual_subscription - j.planned_subscription          as subscription_variance,
    j.actual_usage - j.planned_usage                        as usage_variance
from joined as j
join {{ ref('dim_customer') }} as c using (customer_id)
