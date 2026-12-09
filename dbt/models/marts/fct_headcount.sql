-- Monthly headcount and personnel cost, actual vs plan, by entity and cost center.
-- Actual headcount = people paid in that month's payroll run.
-- Planned headcount = people whose planned start month has been reached.
with periods as (
    select distinct period from {{ ref('stg_budget') }}
),

grid as (
    select p.period, e.entity_code, e.cost_center_code
    from periods as p
    cross join (select distinct entity_code, cost_center_code from {{ ref('stg_employees') }}) as e
),

paid as (
    select
        period, entity_code, cost_center_code,
        count(distinct employee_id) as actual_headcount,
        sum(gross)                  as salary_cost,
        sum(employer_social)        as employer_social_cost
    from {{ ref('stg_payroll') }}
    group by all
),

plan as (
    select
        g.period, g.entity_code, g.cost_center_code,
        count(e.employee_id) filter (where e.planned_start_month <= g.period) as planned_headcount,
        count(e.employee_id) filter (where e.start_month = g.period)          as starters,
        count(e.employee_id) filter (where e.start_month = g.period
                                       and e.planned_start_month > g.period)  as early_starters
    from grid as g
    left join {{ ref('stg_employees') }} as e
        on e.entity_code = g.entity_code and e.cost_center_code = g.cost_center_code
    group by all
),

budget as (
    select
        period, entity_code, cost_center_code,
        sum(amount) filter (where account_code = '5000') as budget_salary_cost,
        sum(amount) filter (where account_code = '5100') as budget_employer_social_cost
    from {{ ref('stg_budget') }}
    group by all
)

select
    g.period,
    cast(g.period || '-01' as date)              as period_start_date,
    g.entity_code,
    g.cost_center_code,
    coalesce(paid.actual_headcount, 0)           as actual_headcount,
    coalesce(plan.planned_headcount, 0)          as planned_headcount,
    coalesce(paid.actual_headcount, 0)
        - coalesce(plan.planned_headcount, 0)    as headcount_variance,
    coalesce(plan.starters, 0)                   as starters,
    coalesce(plan.early_starters, 0)             as early_starters,
    coalesce(paid.salary_cost, 0)                as salary_cost,
    coalesce(paid.employer_social_cost, 0)       as employer_social_cost,
    coalesce(budget.budget_salary_cost, 0)       as budget_salary_cost,
    coalesce(budget.budget_employer_social_cost, 0) as budget_employer_social_cost
from grid as g
left join paid   using (period, entity_code, cost_center_code)
left join plan   using (period, entity_code, cost_center_code)
left join budget using (period, entity_code, cost_center_code)
