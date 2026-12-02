-- Unit cost history (USD). An open-ended period gets valid_to = 9999-12-31 for easy joins.
select
    sku,
    cast(unit_cost as numeric)                                   as unit_cost,
    cast(valid_from as date)                                     as valid_from,
    coalesce(cast(nullif(valid_to, '') as date), date '9999-12-31') as valid_to
from {{ source('raw', 'erp__product_costs') }}
