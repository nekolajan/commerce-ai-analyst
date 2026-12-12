-- One row per order line (product) across all channels: product-level revenue, cost and margin.
-- Dates in America/Los_Angeles, amounts in USD. Sums to fct_order_margin per order for gross
-- revenue, discounts, refunds and COGS (tests/assert_order_lines_match_orders.sql).
-- Refunds are per line (refund line_sku, Amazon refund SKU; whole-order refunds split by net sales).
-- Shipping, payment and marketplace fees stay at order level: splitting them across products
-- would need an arbitrary allocation key.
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
    l.refunds,
    l.gross_revenue - l.discounts - l.refunds       as net_revenue,
    l.cogs,
    l.gross_revenue - l.discounts - l.cogs          as product_margin,
    l.gross_revenue - l.discounts - l.refunds - l.cogs as product_margin_after_refunds
from lines l
left join {{ ref('stg_erp__products') }} p using (sku)
