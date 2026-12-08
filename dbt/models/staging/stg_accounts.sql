select account as account_code, name as account_name, type as account_type
from {{ source('raw', 'accounts') }}
