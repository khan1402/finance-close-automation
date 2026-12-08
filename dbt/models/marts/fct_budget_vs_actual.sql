-- P&L actual vs budget by month, entity, account and cost center.
-- This is the table the variance agent and the CFO dashboard read from.
with actual as (
    select period, entity_code, account_code, cost_center_code, sum(pl_amount) as actual
    from {{ ref('fct_gl_actuals') }}
    where pl_amount is not null
    group by all
),

budget as (
    select period, entity_code, account_code, cost_center_code, sum(amount) as budget
    from {{ ref('fct_budget') }}
    group by all
),

joined as (
    select
        coalesce(a.period, b.period)                     as period,
        coalesce(a.entity_code, b.entity_code)           as entity_code,
        coalesce(a.account_code, b.account_code)         as account_code,
        coalesce(a.cost_center_code, b.cost_center_code) as cost_center_code,
        coalesce(a.actual, 0)                            as actual,
        coalesce(b.budget, 0)                            as budget
    from actual as a
    full outer join budget as b
        using (period, entity_code, account_code, cost_center_code)
)

select
    j.period,
    cast(j.period || '-01' as date)                     as period_start_date,
    j.entity_code,
    j.account_code,
    j.cost_center_code,
    j.actual,
    j.budget,
    j.actual - j.budget                                 as variance,
    round((j.actual - j.budget) / nullif(j.budget, 0), 4) as variance_pct,
    case
        when d.account_type = 'revenue' then j.actual >= j.budget
        else j.actual <= j.budget
    end                                                 as is_favourable
from joined as j
join {{ ref('dim_account') }} as d using (account_code)
