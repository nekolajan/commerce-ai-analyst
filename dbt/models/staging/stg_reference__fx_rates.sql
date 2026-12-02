select
    cast(date as date)            as date,
    currency,
    cast(usd_per_unit as numeric) as usd_per_unit
from {{ source('raw', 'reference__fx_rates') }}
