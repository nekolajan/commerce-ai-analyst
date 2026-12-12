-- One row per webshop customer cohort (month of first order) and month since the first order.
-- Shows what a cohort is worth over time (cumulative CM2 per customer) against what it cost to
-- acquire (nCAC = all ad spend in the cohort month / new customers that month). Blended: the
-- ad spend is not attributed to individual customers.
-- Retention: active_customers / cohort_customers = share of the cohort that ordered in that month;
-- repeat_rate = share of the cohort that has placed a second order by that month (cumulative).
with orders as (
    select
        customer_id,
        cohort_month,
        customer_order_number,
        date_trunc(order_date, month) as order_month,
        net_revenue,
        cm2
    from {{ ref('fct_order_margin') }}
    where channel = 'webshop'
),

cohorts as (
    select cohort_month, count(distinct customer_id) as cohort_customers
    from orders
    group by 1
),

ad_spend as (
    select date_trunc(date, month) as month, sum(ad_spend) as ad_spend
    from {{ ref('fct_channel_margin_daily') }}
    group by 1
),

by_month as (
    select
        cohort_month,
        date_diff(order_month, cohort_month, month) as months_since_first_order,
        count(distinct customer_id)                 as active_customers,
        countif(customer_order_number = 2)          as second_orders,
        count(*)                                    as orders,
        sum(net_revenue)                            as net_revenue,
        sum(cm2)                                    as cm2
    from orders
    group by 1, 2
)

select
    b.cohort_month,
    b.months_since_first_order,
    c.cohort_customers,
    b.active_customers,
    b.orders,
    b.net_revenue,
    b.cm2,
    b.second_orders,
    safe_divide(b.active_customers, c.cohort_customers)                                 as active_rate,
    safe_divide(sum(b.second_orders) over (partition by b.cohort_month order by b.months_since_first_order),
                c.cohort_customers)                                                     as repeat_rate,
    sum(b.cm2) over (partition by b.cohort_month order by b.months_since_first_order)   as cumulative_cm2,
    safe_divide(sum(b.cm2) over (partition by b.cohort_month order by b.months_since_first_order),
                c.cohort_customers)                                                     as cumulative_cm2_per_customer,
    a.ad_spend                                                                          as cohort_ad_spend,
    safe_divide(a.ad_spend, c.cohort_customers)                                         as ncac
from by_month b
join cohorts c using (cohort_month)
left join ad_spend a on a.month = b.cohort_month
