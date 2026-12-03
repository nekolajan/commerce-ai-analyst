-- Data Trust Audit: one row per finding, with its impact relative to net revenue.
with checks as (
    select * from {{ ref('audit_e1_duplicate_orders') }}
    union all select * from {{ ref('audit_e2_refund_period') }}
    union all select * from {{ ref('audit_e3_currency_mislabel') }}
    union all select * from {{ ref('audit_e4_timezone') }}
    union all select * from {{ ref('audit_e5_attribution') }}
    union all select * from {{ ref('audit_e6_cost_basis') }}
),

base as (
    select sum(net_revenue) as net_revenue from {{ ref('fct_order_margin') }}
),

seen as (
    select check_id, check_name, min(date) as first_seen, max(date) as last_seen,
           count(distinct month) as months_affected
    from {{ ref('audit_issues_daily') }}
    group by 1, 2
)

select
    c.check_id,
    c.check_name,
    c.affected_records,
    c.affected_share,
    round(c.impact_usd, 2)                                       as impact_usd,
    -- misstatement: totals are wrong if ignored. timing: totals are right, but revenue lands
    -- in the wrong day or month, so period figures (and daily ROAS) are wrong.
    if(c.check_id in ('E2', 'E4'), 'timing', 'misstatement')     as impact_type,
    safe_divide(abs(c.impact_usd), b.net_revenue)                as impact_share_of_net_revenue,
    case
        when c.check_id in ('E2', 'E4') then 'medium'
        when safe_divide(abs(c.impact_usd), b.net_revenue) >= 0.02  then 'high'
        when safe_divide(abs(c.impact_usd), b.net_revenue) >= 0.002 then 'medium'
        else 'low'
    end                                                          as severity,
    s.first_seen,
    s.last_seen,
    s.months_affected,
    c.finding,
    c.recommendation
from checks c
cross join base b
left join seen s on s.check_id = c.check_id and s.check_name = c.check_name
