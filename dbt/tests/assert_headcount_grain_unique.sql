-- One row per period, entity and cost center.
select period, entity_code, cost_center_code, count(*) as n
from {{ ref('fct_headcount') }}
group by all
having count(*) > 1
