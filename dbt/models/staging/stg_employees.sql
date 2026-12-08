select
    employee_id,
    name                                    as employee_name,
    entity                                  as entity_code,
    cost_center                             as cost_center_code,
    cast(monthly_salary as decimal(18, 2))  as monthly_salary,
    start_month,
    planned_start_month
from {{ source('raw', 'employees') }}
