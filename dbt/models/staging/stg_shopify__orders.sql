-- One row per webshop order.
-- E1: webhook retries deliver some orders twice -> keep the latest ingested copy.
-- E4: created_at is UTC -> order_date is the date in the reporting timezone.
with source as (
    select * from {{ source('raw', 'shopify__orders') }}
),

deduplicated as (
    select *
    from source
    qualify row_number() over (partition by id order by _ingested_at desc) = 1
)

select
    cast(id as int64)                       as order_id,
    name                                    as order_number,
    timestamp(created_at)                   as created_at,
    {{ to_local_date('timestamp(created_at)') }} as order_date,
    cast(customer_id as int64)              as customer_id,
    currency,
    cast(subtotal_price as numeric)         as gross_revenue,
    cast(total_discounts as numeric)        as discounts,
    cast(total_shipping as numeric)         as shipping_income,
    cast(total_tax as numeric)              as tax,
    cast(total_price as numeric)            as total_price,
    financial_status,
    nullif(discount_code, '')               as discount_code,
    nullif(utm_source, '')                  as utm_source,
    nullif(utm_campaign, '')                as utm_campaign
from deduplicated
