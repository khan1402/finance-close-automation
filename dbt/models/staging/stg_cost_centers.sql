select code as cost_center_code, name as cost_center_name
from {{ source('raw', 'cost_centers') }}
