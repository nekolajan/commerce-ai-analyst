-- E1: the same webshop order delivered more than once (webhook retries).
with ranked as (
    select
        id,
        cast(subtotal_price as numeric) - cast(total_discounts as numeric) as items_net,
        row_number() over (partition by id order by _ingested_at desc) as copy_number
    from {{ source('raw', 'shopify__orders') }}
)

select
    'E1'                                                       as check_id,
    'Duplicate webshop orders'                                 as check_name,
    countif(copy_number > 1)                                   as affected_records,
    safe_divide(countif(copy_number > 1), count(distinct id))  as affected_share,
    cast(sum(if(copy_number > 1, items_net, 0)) as numeric)    as impact_usd,
    'Webhook retries deliver the same order twice (same id, later _ingested_at) and duplicate its '
        || 'line items. Without deduplication, revenue and order counts are inflated.' as finding,
    'Deduplicate on order id (keep the latest ingested copy) before any revenue metric.' as recommendation
from ranked
