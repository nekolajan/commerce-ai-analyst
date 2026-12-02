-- E3: wholesale invoices whose exported currency differs from the account's contract currency.
with lines as (
    select l.invoice_id, l.is_currency_mislabelled, l.line_amount, fx.usd_per_unit
    from {{ ref('stg_netsuite__invoice_lines') }} l
    join {{ ref('stg_reference__fx_rates') }} fx
        on fx.date = l.invoice_date and fx.currency = l.currency
)

select
    'E3'                                                                                    as check_id,
    'Wholesale invoices in the wrong currency'                                              as check_name,
    count(distinct if(is_currency_mislabelled, invoice_id, null))                           as affected_records,
    safe_divide(count(distinct if(is_currency_mislabelled, invoice_id, null)), count(distinct invoice_id)) as affected_share,
    cast(sum(if(is_currency_mislabelled, line_amount - line_amount * usd_per_unit, 0)) as numeric) as impact_usd,
    'CAD and GBP invoices are exported with currency USD while amounts stay in the local currency. '
        || 'Taken at face value, wholesale revenue is overstated.'                          as finding,
    'Use the account contract currency for conversion and fix the ERP export mapping.'      as recommendation
from lines
