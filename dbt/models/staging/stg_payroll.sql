select
    run_id,
    period,
    entity                                  as entity_code,
    employee_id,
    cost_center                             as cost_center_code,
    cast(gross as decimal(18, 2))           as gross,
    cast(withholding_tax as decimal(18, 2)) as withholding_tax,
    cast(employer_social as decimal(18, 2)) as employer_social,
    cast(net_pay as decimal(18, 2))         as net_pay,
    cast(pay_date as date)                  as pay_date
from {{ source('raw', 'payroll') }}
