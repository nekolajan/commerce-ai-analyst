-- Every wholesale invoice belongs to a known account, so revenue per account adds up to wholesale revenue.
select o.order_id, o.customer_id
from {{ ref('fct_order_margin') }} o
left join {{ ref('dim_wholesale_accounts') }} a on a.account_id = o.customer_id
where o.channel = 'wholesale' and a.account_id is null
