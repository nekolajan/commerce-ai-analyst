-- Data Trust Audit by day: when each problem occurs and how big it is.
-- Same rules as the audit_e* checks; the daily rows sum to audit_data_trust_report
-- (tests/assert_audit_daily_matches_report.sql). Answers "since when?", "is it still happening?"
-- and "which months are hit?". Dates in America/Los_Angeles.
with e1 as (
    select
        {{ to_local_date('timestamp(created_at)') }}                       as date,
        cast(subtotal_price as numeric) - cast(total_discounts as numeric) as items_net,
        row_number() over (partition by id order by _ingested_at desc)      as copy_number
    from {{ source('raw', 'shopify__orders') }}
),

e2 as (
    select r.refund_date as date, r.amount,
           format_date('%Y-%m', r.refund_date) != format_date('%Y-%m', o.order_date) as is_cross_month
    from {{ ref('stg_shopify__refunds') }} r
    join {{ ref('stg_shopify__orders') }} o using (order_id)
),

e3 as (
    select l.invoice_date as date, l.invoice_id, l.is_currency_mislabelled,
           l.line_amount - l.line_amount * fx.usd_per_unit as overstatement
    from {{ ref('stg_netsuite__invoice_lines') }} l
    join {{ ref('stg_reference__fx_rates') }} fx
        on fx.date = l.invoice_date and fx.currency = l.currency
),

e6 as (
    select s.sale_date as date, s.quantity, c.unit_cost as historical_cost, p.current_unit_cost as current_cost
    from (
        select l.sku, o.order_date as sale_date, l.quantity
        from {{ ref('stg_shopify__order_lines') }} l
        join {{ ref('stg_shopify__orders') }} o using (order_id)
        union all
        select sku, posted_date, quantity
        from {{ ref('stg_amazon__settlements') }}
        where transaction_type = 'Order' and amount_type = 'Principal'
        union all
        select sku, invoice_date, quantity
        from {{ ref('stg_netsuite__invoice_lines') }}
    ) s
    join {{ ref('stg_erp__product_costs') }} c
        on c.sku = s.sku and s.sale_date between c.valid_from and c.valid_to
    join {{ ref('stg_erp__products') }} p on p.sku = s.sku
),

daily as (
    select 'E1' as check_id, 'Duplicate webshop orders' as check_name, date,
           countif(copy_number > 1) as affected_records,
           cast(sum(if(copy_number > 1, items_net, 0)) as numeric) as impact_usd
    from e1 group by 1, 2, 3

    union all
    select 'E2', 'Refunds booked in a later month', date,
           countif(is_cross_month), cast(sum(if(is_cross_month, amount, 0)) as numeric)
    from e2 group by 1, 2, 3

    union all
    select 'E3', 'Wholesale invoices in the wrong currency', date,
           count(distinct if(is_currency_mislabelled, invoice_id, null)),
           cast(sum(if(is_currency_mislabelled, overstatement, 0)) as numeric)
    from e3 group by 1, 2, 3

    union all
    select 'E4', 'UTC timestamps vs reporting timezone', order_date,
           countif(date(created_at) != order_date),
           cast(sum(if(date(created_at) != order_date, gross_revenue - discounts, 0)) as numeric)
    from {{ ref('stg_shopify__orders') }} group by 1, 2, 3

    union all
    select 'E5', 'Ad platform over-attribution: ' || initcap(platform), date,
           count(*), cast(sum(platform_revenue) - sum(warehouse_revenue) as numeric)
    from {{ ref('fct_ad_attribution_daily') }} group by 2, 3

    union all
    select 'E6', 'Current cost used for historical sales', date,
           countif(current_cost != historical_cost),
           cast(sum(quantity * (current_cost - historical_cost)) as numeric)
    from e6 group by 1, 2, 3
)

select check_id, check_name, date, format_date('%Y-%m', date) as month, affected_records, impact_usd
from daily
where affected_records > 0
