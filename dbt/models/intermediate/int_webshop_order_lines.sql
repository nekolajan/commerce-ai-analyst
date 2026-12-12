-- One row per webshop order line, in USD. Sums to int_webshop_orders per order
-- (tests/assert_order_lines_match_orders.sql). COGS uses the cost valid on the order date (E6).
-- Refunds: a refund with line_sku goes to that line; a whole-order refund (no line_sku) is split
-- across the lines by their net sales, which for a full refund is exactly each line's net sales.
with lines as (
    select * from {{ ref('stg_shopify__order_lines') }}
),

orders as (
    select order_id, order_date, customer_id from {{ ref('stg_shopify__orders') }}
),

order_refunds as (
    select order_id, sum(amount) as amount
    from {{ ref('stg_shopify__refunds') }}
    where line_sku is null
    group by 1
),

line_refunds as (
    select order_id, line_sku as sku, sum(amount) as amount
    from {{ ref('stg_shopify__refunds') }}
    where line_sku is not null
    group by 1, 2
)

select
    'webshop:' || cast(l.order_id as string) || ':' || l.sku    as line_id,
    cast(l.order_id as string)                                  as order_id,
    'webshop'                                                   as channel,
    o.order_date,
    cast(o.customer_id as string)                               as customer_id,
    l.sku,
    l.quantity,
    l.quantity * l.unit_price                                   as gross_revenue,
    l.discount                                                  as discounts,
    coalesce(lr.amount, 0)
      + coalesce(orf.amount * safe_divide(
            l.quantity * l.unit_price - l.discount,
            sum(l.quantity * l.unit_price - l.discount) over (partition by l.order_id)), 0)
                                                                as refunds,
    l.quantity * c.unit_cost                                    as cogs   -- null if no cost: not_null test fails
from lines l
join orders o using (order_id)
left join order_refunds orf using (order_id)
left join line_refunds lr using (order_id, sku)
left join {{ ref('stg_erp__product_costs') }} c
    on c.sku = l.sku and o.order_date between c.valid_from and c.valid_to
