select code as entity_code, name as entity_name, country, currency
from {{ source('raw', 'entities') }}
