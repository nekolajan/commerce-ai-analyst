-- One row per webshop customer.
-- Personal data stops here: the e-mail is replaced by a one-way hash. The same address always gives
-- the same hash, so customers can still be matched across systems and counted, but the address
-- cannot be read back. In a client project, prepend a secret salt kept outside the code (read with
-- dbt's env_var function from an environment variable such as EMAIL_HASH_SALT), so common addresses
-- cannot be recovered by hashing guesses.
select
    cast(id as int64)                           as customer_id,
    to_hex(sha256(lower(trim(email))))          as email_hash,
    country,
    timestamp(created_at)                       as created_at,
    cast(lower(accepts_marketing) as bool)      as accepts_marketing
from {{ source('raw', 'shopify__customers') }}
