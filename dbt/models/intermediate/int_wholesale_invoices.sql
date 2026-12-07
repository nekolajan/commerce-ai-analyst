-- One row per wholesale invoice, in USD.
-- Converted with the account's contract currency, not the mislabelled export (E3).
with lines as (
    select * from {{ ref('stg_netsuite__invoice_lines') }}
),

costed as (
    select
        l.invoice_id,
        l.account_id,
        l.invoice_date,
        l.currency,
        l.line_amount,
        l.quantity * c.unit_cost as line_cogs
    from lines l
    left join {{ ref('stg_erp__product_costs') }} c        -- keep the revenue even without a cost
        on c.sku = l.sku and l.invoice_date between c.valid_from and c.valid_to
),

invoices as (
    select
        invoice_id,
        any_value(account_id)   as account_id,
        any_value(invoice_date) as invoice_date,
        any_value(currency)     as currency,
        sum(line_amount)        as gross_local,
        coalesce(sum(line_cogs), 0) as cogs
    from costed
    group by 1
),

freight as (
    select reference_id as invoice_id, sum(cost_usd) as shipping_cost
    from {{ ref('stg_tpl__shipments') }}
    where reference_type = 'wholesale_invoice'
    group by 1
)

select
    i.invoice_id                            as order_id,
    'wholesale'                             as channel,
    i.invoice_date                          as order_date,
    i.account_id                            as customer_id,
    cast(null as string)                    as utm_source,
    cast(null as string)                    as utm_campaign,
    i.gross_local * fx.usd_per_unit         as gross_revenue,
    cast(0 as numeric)                      as discounts,
    cast(0 as numeric)                      as refunds,
    i.cogs,
    cast(0 as numeric)                      as shipping_income,
    coalesce(f.shipping_cost, 0)            as shipping_cost,
    cast(0 as numeric)                      as payment_fees,
    cast(0 as numeric)                      as marketplace_fees
from invoices i
join {{ ref('stg_reference__fx_rates') }} fx
    on fx.date = i.invoice_date and fx.currency = i.currency
left join freight f using (invoice_id)
