select
    shipment_id,
    reference_type,
    reference_id,
    cast(ship_date as date)   as ship_date,
    carrier,
    cast(cost_usd as numeric) as cost_usd
from {{ source('raw', 'tpl__shipments') }}
