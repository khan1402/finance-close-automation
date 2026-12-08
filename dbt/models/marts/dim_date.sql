-- One row per calendar day covering all actuals and budget periods.
with bounds as (
    select min(d) as lo, max(d) as hi
    from (
        select posting_date as d from {{ ref('stg_gl') }}
        union all
        select booking_date from {{ ref('stg_bank') }}
        union all
        select cast(period || '-01' as date) from {{ ref('stg_budget') }}
    )
),

days as (
    select cast(unnest(generate_series(date_trunc('month', lo), last_day(hi), interval 1 day)) as date)
        as date_day
    from bounds
)

select
    date_day,
    strftime(date_day, '%Y-%m')         as period,
    year(date_day)                      as year,
    quarter(date_day)                   as quarter,
    month(date_day)                     as month,
    strftime(date_day, '%b')            as month_name,
    date_day = last_day(date_day)       as is_month_end
from days
