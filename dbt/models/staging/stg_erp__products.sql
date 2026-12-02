-- E6: current_unit_cost is today's cost only. Never use it for past sales;
-- use stg_erp__product_costs (cost history) instead.
select
    sku,
    title,
    category,
    cast(list_price_usd as numeric)    as list_price_usd,
    cast(weight_lb as numeric)         as weight_lb,
    cast(current_unit_cost as numeric) as current_unit_cost
from {{ source('raw', 'erp__products') }}
