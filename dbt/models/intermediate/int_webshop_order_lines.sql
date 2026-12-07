-- One row per webshop order line, in USD. Sums to int_webshop_orders per order
-- (tests/assert_order_lines_match_orders.sql). COGS uses the cost valid on the order date (E6).
with lines as (
    select * from {{ ref('stg_shopify__order_lines') }}
),

orders as (
    select order_id, order_date, customer_id from {{ ref('stg_shopify__orders') }}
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
    l.quantity * c.unit_cost                                    as cogs   -- null if no cost: not_null test fails
from lines l
join orders o using (order_id)
left join {{ ref('stg_erp__product_costs') }} c
    on c.sku = l.sku and o.order_date between c.valid_from and c.valid_to
