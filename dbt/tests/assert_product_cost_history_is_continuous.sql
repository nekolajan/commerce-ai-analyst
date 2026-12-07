-- E6: COGS joins each sale to the cost valid on its date (sale_date between valid_from and valid_to).
-- That only works if each product's cost periods follow each other without gaps or overlaps:
-- a gap means sales on those days find no cost, an overlap means they find two and the line doubles.
-- Returns every broken period (overlap, gap, reversed dates, or more than one open-ended period).
with periods as (
    select
        sku, valid_from, valid_to,
        lead(valid_from) over (partition by sku order by valid_from) as next_valid_from,
        countif(valid_to = date '9999-12-31') over (partition by sku)  as open_periods
    from {{ ref('stg_erp__product_costs') }}
)

select
    sku, valid_from, valid_to, next_valid_from,
    case
        when valid_to < valid_from                                   then 'reversed dates'
        when next_valid_from <= valid_to                             then 'overlap'
        when next_valid_from > date_add(valid_to, interval 1 day)    then 'gap'
        when open_periods != 1                                       then 'open-ended periods: ' || open_periods
    end as problem
from periods
where valid_to < valid_from
   or next_valid_from <= valid_to
   or next_valid_from > date_add(valid_to, interval 1 day)
   or open_periods != 1
