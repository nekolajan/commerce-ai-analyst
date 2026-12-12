-- One row per Amazon order and SKU, in USD. Sums to int_amazon_orders per order.
-- Same rules as the order model: recognised on the posted date of the Order rows, converted at
-- the rate of that date, costed at the unit cost valid on that date.
with principal as (
    select
        order_id,
        sku,
        any_value(channel)  as channel,
        any_value(currency) as currency,
        sum(quantity)       as quantity,
        sum(amount)         as gross_local
    from {{ ref('stg_amazon__settlements') }}
    where transaction_type = 'Order' and amount_type = 'Principal'
    group by 1, 2
),

refunds as (
    select order_id, sku, -sum(amount) as refunds_local
    from {{ ref('stg_amazon__settlements') }}
    where transaction_type = 'Refund' and amount_type = 'Principal'
    group by 1, 2
),

order_dates as (
    select order_id, min(posted_date) as order_date
    from {{ ref('stg_amazon__settlements') }}
    where transaction_type = 'Order' and amount_type = 'Principal'
    group by 1
)

select
    p.channel || ':' || p.order_id || ':' || p.sku          as line_id,
    p.order_id,
    p.channel,
    d.order_date,
    cast(null as string)                                    as customer_id,
    p.sku,
    p.quantity,
    p.gross_local * fx.usd_per_unit                         as gross_revenue,
    cast(0 as numeric)                                      as discounts,
    coalesce(r.refunds_local, 0) * fx.usd_per_unit          as refunds,  -- order-date rate, as the order model
    p.quantity * c.unit_cost                                as cogs
from principal p
join order_dates d using (order_id)
left join refunds r using (order_id, sku)
join {{ ref('stg_reference__fx_rates') }} fx
    on fx.date = d.order_date and fx.currency = p.currency
left join {{ ref('stg_erp__product_costs') }} c     -- no cost -> cogs null -> not_null test fails
    on c.sku = p.sku and d.order_date between c.valid_from and c.valid_to
