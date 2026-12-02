-- Meta and Google campaign performance, one row per platform, campaign and day.
-- `date` is in the ad account timezone (America/Los_Angeles), which is also the reporting
-- timezone. attributed_* are what the platform claims (E5), not what the orders show.
{% set platforms = {'meta': 'meta_ads__campaign_daily', 'google': 'google_ads__campaign_daily'} %}

{% for platform, table in platforms.items() %}
select
    '{{ platform }}'                         as platform,
    cast(date as date)                       as date,
    account_timezone,
    campaign_id,
    campaign_name,
    cast(spend as numeric)                   as spend,
    cast(impressions as int64)               as impressions,
    cast(clicks as int64)                    as clicks,
    cast(attributed_conversions as int64)    as attributed_conversions,
    cast(attributed_revenue as numeric)      as attributed_revenue
from {{ source('raw', table) }}
{% if not loop.last %}union all{% endif %}
{% endfor %}
