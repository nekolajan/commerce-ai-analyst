-- One row per order line.
-- E1: duplicated orders also duplicate their lines (new line_item_id, same order and sku)
--     -> keep one line per (order_id, sku).
with source as (
    select * from {{ source('raw', 'shopify__order_lines') }}
),

deduplicated as (
    select *
    from source
    qualify row_number() over (partition by order_id, sku order by cast(line_item_id as int64)) = 1
)

select
    cast(line_item_id as int64)     as line_item_id,
    cast(order_id as int64)         as order_id,
    sku,
    cast(quantity as int64)         as quantity,
    cast(price as numeric)          as unit_price,
    cast(total_discount as numeric) as discount
from deduplicated
