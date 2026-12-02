-- E5: revenue claimed by ad platforms vs revenue of the orders they drove (UTM-matched).
select
    'E5'                                                                   as check_id,
    'Ad platform over-attribution: ' || initcap(platform)                  as check_name,
    count(*)                                                               as affected_records,
    cast(null as float64)                                                  as affected_share,
    cast(sum(platform_revenue) - sum(warehouse_revenue) as numeric)        as impact_usd,
    initcap(platform) || ' claims ' || format('%.2f', cast(safe_divide(sum(platform_revenue), sum(warehouse_revenue)) as float64))
        || 'x the revenue of the orders it drove (platform ROAS '
        || format('%.2f', cast(safe_divide(sum(platform_revenue), sum(spend)) as float64)) || ' vs actual '
        || format('%.2f', cast(safe_divide(sum(warehouse_revenue), sum(spend)) as float64)) || ').' as finding,
    'Judge campaigns on warehouse revenue (UTM-matched orders), not on platform-reported conversions.' as recommendation
from {{ ref('fct_ad_attribution_daily') }}
group by platform
