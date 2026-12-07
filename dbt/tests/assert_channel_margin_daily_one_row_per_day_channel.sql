-- Grain of fct_channel_margin_daily: one row per day and channel. A duplicate row would double that
-- day's revenue, margin and ad spend in every sum. Returns the duplicated pairs.
select date, channel, count(*) as rows_found
from {{ ref('fct_channel_margin_daily') }}
group by date, channel
having count(*) > 1
