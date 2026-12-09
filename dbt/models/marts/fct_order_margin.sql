-- One row per order across all channels: the single source of truth for true margin.
-- Dates in America/Los_Angeles, amounts in USD.
-- Webshop orders also carry the customer's order number and first-order month (cohort), so revenue
-- splits into new and returning customers. "New" means first order since the data starts (Jan 2025):
-- the first months overstate new customers, because earlier buyers count as new.
with orders as (
    select * from {{ ref('int_webshop_orders') }}
    union all
    select * from {{ ref('int_amazon_orders') }}
    union all
    select * from {{ ref('int_wholesale_invoices') }}
)

, margin as (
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
)

select
    *,
    if(channel = 'webshop',
       row_number() over (partition by channel, customer_id order by order_date, order_id),
       null)                                                    as customer_order_number,
    if(channel = 'webshop',
       row_number() over (partition by channel, customer_id order by order_date, order_id) = 1,
       null)                                                    as is_new_customer,
    if(channel = 'webshop',
       date_trunc(min(order_date) over (partition by channel, customer_id), month),
       null)                                                    as cohort_month
from margin
