-- One row per webshop order with every margin component in USD.
-- Refunds are attributed to the order (E2). COGS uses the cost valid on the order date (E6).
with orders as (
    select * from {{ ref('stg_shopify__orders') }}
),

cogs as (
    select
        l.order_id,
        sum(l.quantity * c.unit_cost) as cogs
    from {{ ref('stg_shopify__order_lines') }} l
    join orders o using (order_id)
    join {{ ref('stg_erp__product_costs') }} c
        on c.sku = l.sku
       and o.order_date between c.valid_from and c.valid_to
    group by 1
),

refunds as (
    select order_id, sum(amount) as refunds
    from {{ ref('stg_shopify__refunds') }}
    group by 1
),

payment_fees as (
    select order_id, sum(fee) as payment_fees
    from {{ ref('stg_stripe__charges') }}
    group by 1
),

shipping as (
    select safe_cast(reference_id as int64) as order_id, sum(cost_usd) as shipping_cost
    from {{ ref('stg_tpl__shipments') }}
    where reference_type = 'webshop_order'
    group by 1
)

select
    cast(o.order_id as string)              as order_id,
    'webshop'                               as channel,
    o.order_date,
    cast(o.customer_id as string)           as customer_id,
    o.utm_source,
    o.utm_campaign,
    o.gross_revenue,
    o.discounts,
    coalesce(r.refunds, 0)                  as refunds,
    coalesce(c.cogs, 0)                     as cogs,
    o.shipping_income,
    coalesce(s.shipping_cost, 0)            as shipping_cost,
    coalesce(p.payment_fees, 0)             as payment_fees,
    cast(0 as numeric)                      as marketplace_fees
from orders o
left join cogs c using (order_id)
left join refunds r using (order_id)
left join payment_fees p using (order_id)
left join shipping s using (order_id)
