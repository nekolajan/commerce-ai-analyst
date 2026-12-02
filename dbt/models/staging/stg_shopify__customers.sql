select
    cast(id as int64)                as customer_id,
    email,
    country,
    timestamp(created_at)            as created_at,
    cast(lower(accepts_marketing) as bool) as accepts_marketing
from {{ source('raw', 'shopify__customers') }}
