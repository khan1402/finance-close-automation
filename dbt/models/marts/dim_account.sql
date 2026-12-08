-- Chart of accounts with reporting attributes used by the P&L and Power BI.
select
    account_code,
    account_name,
    account_type,
    case when account_type in ('revenue', 'expense') then 'PL' else 'BS' end as statement,
    case
        when account_type = 'revenue' then 'Revenue'
        when account_code = '4000' then 'Cost of revenue'
        when account_code in ('5000', '5100') then 'Personnel'
        when account_type = 'expense' then 'Operating expenses'
        else 'Balance sheet'
    end                                                                     as pl_group,
    case
        when account_type = 'revenue' then 1
        when account_code = '4000' then 2
        when account_code in ('5000', '5100') then 3
        when account_type = 'expense' then 4
        else 9
    end                                                                     as pl_sort
from {{ ref('stg_accounts') }}
