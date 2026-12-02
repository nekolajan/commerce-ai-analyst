-- One row per settlement line (order principal, commission, FBA fee, refund...).
-- Amounts are in the marketplace currency; posted_date is UTC (E4).
select
    settlement_id,
    marketplace,
    concat('amazon_', lower(marketplace))         as channel,
    currency,
    timestamp(posted_date)                        as posted_at,
    {{ to_local_date('timestamp(posted_date)') }} as posted_date,
    order_id,
    sku,
    cast(quantity as int64)                       as quantity,
    transaction_type,
    amount_type,
    cast(amount as numeric)                       as amount
from {{ source('raw', 'amazon__settlements') }}
