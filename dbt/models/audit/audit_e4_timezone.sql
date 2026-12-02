-- E4: orders that fall on a different calendar day in UTC than in the reporting timezone.
select
    'E4'                                                                   as check_id,
    'UTC timestamps vs reporting timezone'                                 as check_name,
    countif(date(created_at) != order_date)                                as affected_records,
    safe_divide(countif(date(created_at) != order_date), count(*))         as affected_share,
    cast(sum(if(date(created_at) != order_date, gross_revenue - discounts, 0)) as numeric) as impact_usd,
    'Shop, payment and Amazon timestamps are UTC; ad platforms report in America/Los_Angeles. '
        || 'Bucketing orders by UTC date puts this revenue on the wrong day and misaligns daily ROAS.' as finding,
    'Convert every timestamp to the reporting timezone before aggregating by day.'                 as recommendation
from {{ ref('stg_shopify__orders') }}
