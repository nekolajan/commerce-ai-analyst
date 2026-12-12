-- One row per wholesale account (NetSuite customer): name, country, contract currency and its
-- invoice history. Join to fct_order_margin on customer_id = account_id (channel = 'wholesale').
with invoices as (
    select
        customer_id                 as account_id,
        min(order_date)             as first_invoice_date,
        max(order_date)             as last_invoice_date,
        count(*)                    as invoices,
        sum(net_revenue)            as lifetime_net_revenue,
        sum(cm2)                    as lifetime_cm2
    from {{ ref('fct_order_margin') }}
    where channel = 'wholesale'
    group by 1
)

select
    a.account_id,
    a.account_name,
    a.country,
    a.contract_currency,
    i.first_invoice_date,
    i.last_invoice_date,
    coalesce(i.invoices, 0)                 as invoices,
    coalesce(i.lifetime_net_revenue, 0)     as lifetime_net_revenue,
    coalesce(i.lifetime_cm2, 0)             as lifetime_cm2
from {{ ref('stg_netsuite__customers') }} a
left join invoices i using (account_id)
