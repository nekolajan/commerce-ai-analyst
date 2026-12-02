-- One row per wholesale invoice line.
-- E3: after an ERP integration change, some CAD/GBP invoices are exported with currency = USD
--     while the amounts stay in the local currency. The account's contract currency is the
--     reliable one, so it becomes `currency`; the exported value is kept for the audit.
with lines as (
    select * from {{ source('raw', 'netsuite__invoice_lines') }}
),

accounts as (
    select account_id, currency as contract_currency
    from {{ source('raw', 'netsuite__customers') }}
)

select
    l.invoice_id,
    l.account_id,
    l.account_name,
    cast(l.invoice_date as date)          as invoice_date,
    a.contract_currency                   as currency,
    l.currency                            as reported_currency,
    l.currency != a.contract_currency     as is_currency_mislabelled,
    l.sku,
    cast(l.quantity as int64)             as quantity,
    cast(l.unit_price as numeric)         as unit_price,
    cast(l.line_amount as numeric)        as line_amount,
    l.status
from lines l
left join accounts a using (account_id)
