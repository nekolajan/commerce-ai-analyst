-- One row per wholesale invoice and SKU, in USD. Sums to int_wholesale_invoices per invoice.
-- Converted with the account's contract currency, not the mislabelled export (E3).
with lines as (
    select
        invoice_id,
        sku,
        any_value(account_id)   as account_id,
        any_value(invoice_date) as invoice_date,
        any_value(currency)     as currency,
        sum(quantity)           as quantity,
        sum(line_amount)        as line_amount
    from {{ ref('stg_netsuite__invoice_lines') }}
    group by 1, 2
)

select
    'wholesale:' || l.invoice_id || ':' || l.sku    as line_id,
    l.invoice_id                                    as order_id,
    'wholesale'                                     as channel,
    l.invoice_date                                  as order_date,
    l.account_id                                    as customer_id,
    l.sku,
    l.quantity,
    l.line_amount * fx.usd_per_unit                 as gross_revenue,
    cast(0 as numeric)                              as discounts,
    cast(0 as numeric)                              as refunds,
    l.quantity * c.unit_cost                        as cogs
from lines l
join {{ ref('stg_reference__fx_rates') }} fx
    on fx.date = l.invoice_date and fx.currency = l.currency
left join {{ ref('stg_erp__product_costs') }} c     -- no cost -> cogs null -> not_null test fails
    on c.sku = l.sku and l.invoice_date between c.valid_from and c.valid_to
