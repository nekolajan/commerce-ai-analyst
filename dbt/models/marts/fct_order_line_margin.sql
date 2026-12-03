-- One row per order line (product) across all channels: product-level revenue, cost and margin.
-- Dates in America/Los_Angeles, amounts in USD. Sums to fct_order_margin per order for gross
-- revenue, discounts and COGS (tests/assert_order_lines_match_orders.sql).
-- Refunds, shipping, payment and marketplace fees stay at order level: splitting them across
-- products would need an arbitrary allocation key. Product margin is therefore before refunds.
with lines as (
    select * from {{ ref('int_webshop_order_lines') }}
    union all
    select * from {{ ref('int_amazon_order_lines') }}
    union all
    select * from {{ ref('int_wholesale_invoice_lines') }}
)

select
    l.line_id,
    l.order_id,
    l.channel,
    l.order_date,
    l.customer_id,
    l.sku,
    p.title                                         as product_title,
    p.category,
    l.quantity,
    l.gross_revenue,
    l.discounts,
    l.gross_revenue - l.discounts                   as net_sales,
    l.cogs,
    l.gross_revenue - l.discounts - l.cogs          as product_margin
from lines l
left join {{ ref('stg_erp__products') }} p using (sku)
