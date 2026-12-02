select
    charge_id,
    cast(order_id as int64)  as order_id,
    timestamp(created)       as created_at,
    cast(amount as numeric)  as amount,
    upper(currency)          as currency,
    cast(fee as numeric)     as fee
from {{ source('raw', 'stripe__charges') }}
