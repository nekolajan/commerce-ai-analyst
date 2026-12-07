-- The intermediate models use inner joins (FX rates, costs). A missing rate or cost would drop an
-- order silently. Every order in staging must therefore still be there, per channel group.
with staged as (
    select 'webshop' as channel_group, count(*) as orders
    from {{ ref('stg_shopify__orders') }}
    union all
    select 'amazon', count(distinct order_id)
    from {{ ref('stg_amazon__settlements') }}
    where transaction_type = 'Order' and amount_type = 'Principal'
    union all
    select 'wholesale', count(distinct invoice_id)
    from {{ ref('stg_netsuite__invoice_lines') }}
),

built as (
    select 'webshop' as channel_group, count(*) as orders from {{ ref('int_webshop_orders') }}
    union all
    select 'amazon', count(*) from {{ ref('int_amazon_orders') }}
    union all
    select 'wholesale', count(*) from {{ ref('int_wholesale_invoices') }}
)

select s.channel_group, s.orders as orders_in_staging, b.orders as orders_in_intermediate
from staged s
join built b using (channel_group)
where s.orders != b.orders
