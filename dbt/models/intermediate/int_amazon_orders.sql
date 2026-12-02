-- One row per Amazon order, in USD.
-- The settlement export has no order date: the order is recognised on the posted date of its
-- Order rows, and refunds are attributed back to the order via order_id (E2).
-- Amounts are converted at the rate of the order date.
with settlements as (
    select * from {{ ref('stg_amazon__settlements') }}
),

orders as (
    select
        order_id,
        any_value(channel)  as channel,
        any_value(currency) as currency,
        min(posted_date)    as order_date,
        any_value(sku)      as sku,
        sum(quantity)       as quantity
    from settlements
    where transaction_type = 'Order' and amount_type = 'Principal'
    group by 1
),

amounts as (
    select
        order_id,
        sum(if(transaction_type = 'Order'  and amount_type = 'Principal', amount, 0))  as gross_local,
        -sum(if(transaction_type = 'Refund' and amount_type = 'Principal', amount, 0)) as refunds_local,
        -sum(if(amount_type in ('Commission', 'FBAPerUnitFulfillmentFee'), amount, 0)) as fees_local
    from settlements
    group by 1
)

select
    o.order_id,
    o.channel,
    o.order_date,
    cast(null as string)                    as customer_id,
    cast(null as string)                    as utm_source,
    cast(null as string)                    as utm_campaign,
    a.gross_local * fx.usd_per_unit         as gross_revenue,
    cast(0 as numeric)                      as discounts,
    a.refunds_local * fx.usd_per_unit       as refunds,
    o.quantity * c.unit_cost                as cogs,
    cast(0 as numeric)                      as shipping_income,
    cast(0 as numeric)                      as shipping_cost,
    cast(0 as numeric)                      as payment_fees,
    a.fees_local * fx.usd_per_unit          as marketplace_fees
from orders o
join amounts a using (order_id)
join {{ ref('stg_reference__fx_rates') }} fx
    on fx.date = o.order_date and fx.currency = o.currency
join {{ ref('stg_erp__product_costs') }} c
    on c.sku = o.sku and o.order_date between c.valid_from and c.valid_to
