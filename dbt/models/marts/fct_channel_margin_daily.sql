-- One row per day and channel: margin after marketing (CM3).
-- Meta + Google spend is allocated to the webshop channel; both are on the reporting
-- timezone calendar, so orders and spend line up by day (E4).
with order_totals as (
    select
        order_date        as date,
        channel,
        count(*)          as orders,
        sum(gross_revenue)    as gross_revenue,
        sum(discounts)        as discounts,
        sum(refunds)          as refunds,
        sum(net_revenue)      as net_revenue,
        sum(cogs)             as cogs,
        sum(cm1)              as cm1,
        sum(shipping_income)  as shipping_income,
        sum(shipping_cost)    as shipping_cost,
        sum(payment_fees)     as payment_fees,
        sum(marketplace_fees) as marketplace_fees,
        sum(cm2)              as cm2,
        countif(is_new_customer)                          as new_customers,
        countif(not is_new_customer)                      as returning_orders,
        sum(if(is_new_customer, net_revenue, 0))          as new_customer_revenue,
        sum(if(not is_new_customer, net_revenue, 0))      as returning_revenue
    from {{ ref('fct_order_margin') }}
    group by 1, 2
),

ad_totals as (
    select date, 'webshop' as channel, sum(spend) as ad_spend
    from {{ ref('stg_ads__campaign_daily') }}
    group by 1, 2
)

select
    date,
    channel,
    coalesce(orders, 0)           as orders,
    coalesce(gross_revenue, 0)    as gross_revenue,
    coalesce(discounts, 0)        as discounts,
    coalesce(refunds, 0)          as refunds,
    coalesce(net_revenue, 0)      as net_revenue,
    coalesce(cogs, 0)             as cogs,
    coalesce(cm1, 0)              as cm1,
    coalesce(shipping_income, 0)  as shipping_income,
    coalesce(shipping_cost, 0)    as shipping_cost,
    coalesce(payment_fees, 0)     as payment_fees,
    coalesce(marketplace_fees, 0) as marketplace_fees,
    coalesce(cm2, 0)              as cm2,
    coalesce(ad_spend, 0)         as ad_spend,
    coalesce(cm2, 0) - coalesce(ad_spend, 0) as cm3,
    coalesce(new_customers, 0)        as new_customers,
    coalesce(returning_orders, 0)     as returning_orders,
    coalesce(new_customer_revenue, 0) as new_customer_revenue,
    coalesce(returning_revenue, 0)    as returning_revenue
from order_totals
full outer join ad_totals using (date, channel)
