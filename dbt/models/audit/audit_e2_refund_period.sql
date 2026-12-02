-- E2: refunds booked in a different month than the order they belong to.
with refunds as (
    select r.amount, r.refund_date, o.order_date,
           format_date('%Y-%m', r.refund_date) != format_date('%Y-%m', o.order_date) as is_cross_month
    from {{ ref('stg_shopify__refunds') }} r
    join {{ ref('stg_shopify__orders') }} o using (order_id)
),

monthly_shift as (
    select month, sum(by_refund_date) - sum(by_order_date) as shift
    from (
        select format_date('%Y-%m', refund_date) as month, amount as by_refund_date, 0 as by_order_date from refunds
        union all
        select format_date('%Y-%m', order_date), 0, amount from refunds
    )
    group by 1
)

select
    'E2'                                                       as check_id,
    'Refunds booked in a later month'                          as check_name,
    countif(is_cross_month)                                    as affected_records,
    safe_divide(countif(is_cross_month), count(*))             as affected_share,
    cast(sum(if(is_cross_month, amount, 0)) as numeric)        as impact_usd,
    'Refunds arrive days or weeks after the order. Booking them by refund date instead of order date '
        || 'moves monthly net revenue by up to $'
        || format("%'d", (select cast(round(max(abs(shift))) as int64) from monthly_shift)) || '.' as finding,
    'Attribute refunds to the original order date for margin reporting; keep refund date for cash views.' as recommendation
from refunds
