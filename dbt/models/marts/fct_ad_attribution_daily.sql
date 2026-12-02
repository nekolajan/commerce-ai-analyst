-- One row per platform, campaign and day: what the platform claims vs what the orders show.
-- Warehouse revenue = webshop item revenue after discounts of orders whose utm_campaign
-- matches the campaign, on the same reporting-timezone day (E5).
with ads as (
    select * from {{ ref('stg_ads__campaign_daily') }}
),

warehouse as (
    select
        order_date      as date,
        utm_campaign    as campaign_name,
        count(*)        as orders,
        sum(gross_revenue - discounts) as revenue
    from {{ ref('fct_order_margin') }}
    where channel = 'webshop' and utm_campaign is not null
    group by 1, 2
)

select
    a.date,
    a.platform,
    a.campaign_id,
    a.campaign_name,
    a.spend,
    a.clicks,
    a.impressions,
    a.attributed_conversions                         as platform_conversions,
    a.attributed_revenue                             as platform_revenue,
    coalesce(w.orders, 0)                            as warehouse_orders,
    coalesce(w.revenue, 0)                           as warehouse_revenue,
    safe_divide(a.attributed_revenue, a.spend)       as platform_roas,
    safe_divide(coalesce(w.revenue, 0), a.spend)     as warehouse_roas
from ads a
left join warehouse w
    on w.date = a.date and w.campaign_name = a.campaign_name
