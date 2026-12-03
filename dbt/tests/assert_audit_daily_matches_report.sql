-- The daily audit must add up to the summary report for every check (impact within one dollar).
-- Records are not compared: E1 and E3 count distinct orders and invoices in the report.
with daily as (
    select check_id, check_name, sum(impact_usd) as impact_usd
    from {{ ref('audit_issues_daily') }}
    group by 1, 2
)

select r.check_id, r.check_name, r.impact_usd as report_impact, d.impact_usd as daily_impact
from {{ ref('audit_data_trust_report') }} r
left join daily d on d.check_id = r.check_id and d.check_name = r.check_name
where abs(coalesce(r.impact_usd, 0) - coalesce(d.impact_usd, 0)) > 1
