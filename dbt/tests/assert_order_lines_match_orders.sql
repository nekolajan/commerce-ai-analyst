-- Product lines must add up to their order: gross revenue, discounts, refunds and COGS within one cent.
with lines as (
    select channel, order_id,
           sum(gross_revenue) as gross_revenue, sum(discounts) as discounts,
           sum(refunds) as refunds, sum(cogs) as cogs
    from {{ ref('fct_order_line_margin') }}
    group by 1, 2
),

orders as (
    select channel, order_id, gross_revenue, discounts, refunds, cogs
    from {{ ref('fct_order_margin') }}
)

select
    coalesce(o.channel, l.channel)  as channel,
    coalesce(o.order_id, l.order_id) as order_id,
    o.gross_revenue as order_gross, l.gross_revenue as lines_gross,
    o.discounts as order_discounts, l.discounts as lines_discounts,
    o.refunds as order_refunds, l.refunds as lines_refunds,
    o.cogs as order_cogs, l.cogs as lines_cogs
from orders o
full outer join lines l on l.channel = o.channel and l.order_id = o.order_id
where abs(coalesce(o.gross_revenue, 0) - coalesce(l.gross_revenue, 0)) > 0.01
   or abs(coalesce(o.discounts, 0) - coalesce(l.discounts, 0)) > 0.01
   or abs(coalesce(o.refunds, 0) - coalesce(l.refunds, 0)) > 0.01
   or abs(coalesce(o.cogs, 0) - coalesce(l.cogs, 0)) > 0.01
