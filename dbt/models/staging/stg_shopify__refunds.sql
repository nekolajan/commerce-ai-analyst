-- One row per refund. Refunds arrive days or weeks after the order (E2):
-- refund_date is kept for cash views, but margin models attribute refunds to the order.
select
    cast(refund_id as int64)                     as refund_id,
    cast(order_id as int64)                      as order_id,
    timestamp(created_at)                        as created_at,
    {{ to_local_date('timestamp(created_at)') }} as refund_date,
    cast(amount as numeric)                      as amount,
    currency,
    nullif(line_sku, '')                         as line_sku
from {{ source('raw', 'shopify__refunds') }}
