-- E6: what COGS would be if the current product cost were used for past sales.
with sold as (
    select l.sku, o.order_date as sale_date, l.quantity
    from {{ ref('stg_shopify__order_lines') }} l
    join {{ ref('stg_shopify__orders') }} o using (order_id)
    union all
    select sku, posted_date, quantity
    from {{ ref('stg_amazon__settlements') }}
    where transaction_type = 'Order' and amount_type = 'Principal'
    union all
    select sku, invoice_date, quantity
    from {{ ref('stg_netsuite__invoice_lines') }}
),

costed as (
    select s.quantity, c.unit_cost as historical_cost, p.current_unit_cost as current_cost
    from sold s
    join {{ ref('stg_erp__product_costs') }} c
        on c.sku = s.sku and s.sale_date between c.valid_from and c.valid_to
    join {{ ref('stg_erp__products') }} p on p.sku = s.sku
)

select
    'E6'                                                                       as check_id,
    'Current cost used for historical sales'                                   as check_name,
    countif(current_cost != historical_cost)                                   as affected_records,
    safe_divide(countif(current_cost != historical_cost), count(*))            as affected_share,
    cast(sum(quantity * (current_cost - historical_cost)) as numeric)          as impact_usd,
    "The product master only holds today's unit cost. Most products had a supplier price increase, "
        || 'so using it for past sales overstates COGS and understates margin.' as finding,
    'Join sales to the cost valid on the sale date (product cost history).'   as recommendation
from costed
