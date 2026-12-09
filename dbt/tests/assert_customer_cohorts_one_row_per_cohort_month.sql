-- Grain of fct_customer_cohorts: one row per cohort and month since the first order.
select cohort_month, months_since_first_order, count(*) as rows_found
from {{ ref('fct_customer_cohorts') }}
group by 1, 2
having count(*) > 1
