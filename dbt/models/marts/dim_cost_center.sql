select cost_center_code, cost_center_name from {{ ref('stg_cost_centers') }}
union all
select 'NONE', 'Not allocated'
