-- One row per order across all channels: the single source of truth for true margin.
-- Dates in America/Los_Angeles, amounts in USD.
with orders as (
    select * from {{ ref('int_webshop_orders') }}
    union all
    select * from {{ ref('int_amazon_orders') }}
    union all
    select * from {{ ref('int_wholesale_invoices') }}
)

select
    order_id,
    channel,
    order_date,
    customer_id,
    utm_source,
    utm_campaign,
    gross_revenue,
    discounts,
    refunds,
    gross_revenue - discounts - refunds                         as net_revenue,
    cogs,
    gross_revenue - discounts - refunds - cogs                  as cm1,
    shipping_income,
    shipping_cost,
    payment_fees,
    marketplace_fees,
    gross_revenue - discounts - refunds - cogs
        + shipping_income - shipping_cost - payment_fees - marketplace_fees as cm2
from orders
