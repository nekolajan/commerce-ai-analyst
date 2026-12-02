select
    account_id,
    account_name,
    country,
    currency as contract_currency
from {{ source('raw', 'netsuite__customers') }}
