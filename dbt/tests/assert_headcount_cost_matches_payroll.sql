-- Personnel cost in the headcount mart must equal total payroll, to the cent.
select abs(h.total - p.total) as difference
from (select sum(salary_cost + employer_social_cost) as total from {{ ref('fct_headcount') }}) as h
cross join (select sum(gross + employer_social) as total from {{ ref('stg_payroll') }}) as p
where abs(h.total - p.total) > 0.005
