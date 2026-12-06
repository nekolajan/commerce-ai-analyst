-- E1: duplicated webshop orders also duplicate their lines, with a new line_item_id. A unique test on
-- line_item_id therefore passes even on raw data; the real guarantee of the dedupe is one line per
-- (order_id, sku). Returns the pairs that occur more than once.
select order_id, sku, count(*) as lines
from {{ ref('stg_shopify__order_lines') }}
group by order_id, sku
having count(*) > 1
