-- Grain of fct_ad_attribution_daily: one row per day and campaign. A duplicate row would double the
-- campaign's spend and revenue, and with it ROAS, CPA and the over-claim. Returns the duplicated pairs.
select date, campaign_id, count(*) as rows_found
from {{ ref('fct_ad_attribution_daily') }}
group by date, campaign_id
having count(*) > 1
