select entity_code, entity_name, country, currency
from {{ ref('stg_entities') }}
